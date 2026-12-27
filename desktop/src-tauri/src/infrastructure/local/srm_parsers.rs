use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::Read;
use std::path::{Component, Path, PathBuf};
use std::process::Stdio;

use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use tokio::process::Command;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    ParserApplyResultDto, ParserDiffDto, ParserDiffLineDto, SrmParserEntryDto, SrmParserSpecDto,
    SrmParsersListDto,
};
use crate::infrastructure::local::pc_agent;
use crate::infrastructure::local::srm::{
    expand_tilde, format_value_brief, is_srm_running, load_user_configurations, next_backup_path,
    parse_preset_template, parse_preset_template_for_kind, resolve_srm_user_data_dir,
    write_file_atomic, DIFF_FIELDS, MAX_SRM_CONFIG_BYTES, SRM_CONFIG_FILENAME,
};

pub const DEFAULT_MEMCARD_PARSER_ID: &str = "179768919582479927";
pub const MAX_MEMCARD_PARSERS: usize = 20;
pub const MAX_PARSER_TITLE_LEN: usize = 120;

const MEMCARD_TITLE_PREFIX: &str = "memcard";
const PARSER_ID_HASH_DOMAIN: &[u8] = b"memcard-srm-parser-v1";
const MIN_18_DIGIT_ID: u64 = 100_000_000_000_000_000;
const RANGE_18_DIGIT_ID: u64 = 900_000_000_000_000_000;

fn json_parser_id(obj: &Map<String, Value>) -> Option<String> {
    match obj.get("parserId") {
        Some(Value::String(s)) => {
            let trimmed = s.trim();
            (!trimmed.is_empty()).then(|| trimmed.to_string())
        }
        Some(Value::Number(n)) => Some(n.to_string()),
        _ => None,
    }
}

/// Identifica se um objeto de `userConfigurations.json` pertence ao MemCard.
pub fn is_memcard_parser(item: &Value) -> bool {
    let Some(obj) = item.as_object() else {
        return false;
    };
    if let Some(title) = obj.get("configTitle").and_then(Value::as_str) {
        let trimmed = title.trim();
        if trimmed.len() >= MEMCARD_TITLE_PREFIX.len()
            && trimmed[..MEMCARD_TITLE_PREFIX.len()].eq_ignore_ascii_case(MEMCARD_TITLE_PREFIX)
        {
            return true;
        }
    }
    json_parser_id(obj).as_deref() == Some(DEFAULT_MEMCARD_PARSER_ID)
}

fn title_starts_with_memcard(title: &str) -> bool {
    let trimmed = title.trim();
    trimmed.len() >= MEMCARD_TITLE_PREFIX.len()
        && trimmed[..MEMCARD_TITLE_PREFIX.len()].eq_ignore_ascii_case(MEMCARD_TITLE_PREFIX)
}

fn has_control_chars(value: &str) -> bool {
    value.chars().any(char::is_control)
}

fn normalize_rom_directory(raw: &str, title: &str) -> AppResult<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(String::new());
    }
    if has_control_chars(trimmed) {
        return Err(DomainError::Validation(format!(
            "O diretório do parser '{title}' contém caracteres de controle inválidos."
        )));
    }
    let expanded = expand_tilde(trimmed);
    if expanded
        .components()
        .any(|c| matches!(c, Component::ParentDir))
    {
        return Err(DomainError::Validation(format!(
            "O diretório do parser '{title}' não pode conter '..'."
        )));
    }
    if !expanded.is_absolute() {
        return Err(DomainError::Validation(format!(
            "O diretório do parser '{title}' deve ser um caminho absoluto (ou iniciar com '~/')."
        )));
    }
    let mut normalized = expanded.to_string_lossy().into_owned();
    while normalized.len() > 1 && normalized.ends_with('/') {
        normalized.pop();
    }
    Ok(normalized)
}

fn normalize_parser_kind(raw: Option<&str>) -> AppResult<String> {
    match raw.map(str::trim).filter(|s| !s.is_empty()) {
        None | Some("windows") => Ok("windows".to_string()),
        Some("switch_recomp" | "recomp" | "native") => Ok("switch_recomp".to_string()),
        Some(other) => Err(DomainError::Validation(format!(
            "Tipo de parser inválido: '{other}'. Use 'windows' ou 'switch_recomp' (Nativos / Recompilados)."
        ))),
    }
}

fn infer_parser_kind(obj: &Map<String, Value>) -> String {
    let exec_args = obj
        .get("executableArgs")
        .and_then(Value::as_str)
        .unwrap_or("");
    let exec_path = obj
        .get("executable")
        .and_then(Value::as_object)
        .and_then(|e| e.get("path"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let title_low = obj
        .get("configTitle")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_lowercase();
    let rom_dir_low = obj
        .get("romDirectory")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim_end_matches('/')
        .to_lowercase();
    if exec_args.contains("--wrap-auto")
        || exec_path.contains("memcard-switch-sync")
        || title_low.contains("recomp")
        || title_low.contains("nativo")
        || rom_dir_low.ends_with("/recomps")
    {
        return "switch_recomp".to_string();
    }
    "windows".to_string()
}

struct NormalizedSpec {
    parser_id: Option<String>,
    config_title: String,
    rom_directory: String,
    parser_kind: String,
    compat_tool_name: Option<String>,
    disabled: Option<bool>,
}

fn validate_and_normalize_specs(
    specs: &[SrmParserSpecDto],
    external_titles_lower: &BTreeSet<String>,
) -> AppResult<Vec<NormalizedSpec>> {
    if specs.is_empty() {
        return Err(DomainError::Validation(
            "Configure ao menos 1 parser MemCard.".into(),
        ));
    }
    if specs.len() > MAX_MEMCARD_PARSERS {
        return Err(DomainError::Validation(format!(
            "Número máximo de parsers MemCard excedido (máx. {MAX_MEMCARD_PARSERS})."
        )));
    }

    let mut seen_titles = BTreeSet::new();
    let mut seen_dirs = BTreeSet::new();
    let mut out = Vec::with_capacity(specs.len());

    for spec in specs {
        let title = spec.config_title.trim().to_string();
        if title.is_empty() {
            return Err(DomainError::Validation(
                "Todo parser precisa ter um nome (configTitle).".into(),
            ));
        }
        if title.chars().count() > MAX_PARSER_TITLE_LEN {
            return Err(DomainError::Validation(format!(
                "O nome do parser '{title}' excede o limite de {MAX_PARSER_TITLE_LEN} caracteres."
            )));
        }
        if has_control_chars(&title) {
            return Err(DomainError::Validation(format!(
                "O nome do parser '{title}' contém caracteres inválidos."
            )));
        }
        let parser_id = spec
            .parser_id
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(ToString::to_string);
        let is_legacy_default_id = parser_id.as_deref() == Some(DEFAULT_MEMCARD_PARSER_ID);

        if !title_starts_with_memcard(&title) && !is_legacy_default_id {
            return Err(DomainError::Validation(format!(
                "O nome do parser '{title}' deve começar com 'MemCard' para evitar colisão com parsers externos."
            )));
        }

        let title_lower = title.to_lowercase();
        if external_titles_lower.contains(&title_lower) {
            return Err(DomainError::Conflict(format!(
                "Já existe um parser externo chamado '{title}' em userConfigurations.json."
            )));
        }
        if !seen_titles.insert(title_lower) {
            return Err(DomainError::Validation(format!(
                "Há mais de um parser com o nome '{title}'. Use nomes distintos."
            )));
        }

        let parser_kind = normalize_parser_kind(spec.parser_kind.as_deref())?;
        let rom_directory = normalize_rom_directory(&spec.rom_directory, &title)?;
        if !rom_directory.is_empty() && !seen_dirs.insert((parser_kind.clone(), rom_directory.clone())) {
            return Err(DomainError::Validation(format!(
                "O diretório '{rom_directory}' está duplicado em mais de um parser do mesmo tipo."
            )));
        }

        let compat_tool_name = if let Some(raw_tool) = spec.compat_tool_name.as_deref() {
            let trimmed = raw_tool.trim();
            if has_control_chars(trimmed) {
                return Err(DomainError::Validation(format!(
                    "A versão do Proton do parser '{title}' contém caracteres inválidos."
                )));
            }
            Some(trimmed.to_string())
        } else {
            None
        };

        out.push(NormalizedSpec {
            parser_id,
            config_title: title,
            rom_directory,
            parser_kind,
            compat_tool_name,
            disabled: spec.disabled,
        });
    }

    Ok(out)
}

fn generate_unique_parser_id(
    title: &str,
    rom_dir: &str,
    default_title: &str,
    used_ids: &BTreeSet<String>,
) -> String {
    if title == default_title && !used_ids.contains(DEFAULT_MEMCARD_PARSER_ID) {
        return DEFAULT_MEMCARD_PARSER_ID.to_string();
    }

    for attempt in 0u64..10_000 {
        let mut hasher = Sha256::new();
        hasher.update(PARSER_ID_HASH_DOMAIN);
        hasher.update(b"\0");
        hasher.update(title.as_bytes());
        hasher.update(b"\0");
        hasher.update(rom_dir.as_bytes());
        hasher.update(b"\0");
        hasher.update(attempt.to_le_bytes());
        let digest = hasher.finalize();
        let mut bytes = [0u8; 8];
        bytes.copy_from_slice(&digest[..8]);
        let value = MIN_18_DIGIT_ID + (u64::from_le_bytes(bytes) % RANGE_18_DIGIT_ID);
        let candidate = value.to_string();
        if !used_ids.contains(&candidate) {
            return candidate;
        }
    }

    unreachable!("SHA-256 loop exhausted while generating unique 18-digit parserId")
}

/// Lista os parsers gerenciados pelo MemCard em `userConfigurations.json`.
pub fn list_memcard_parsers(user_data_dir: Option<&str>) -> AppResult<SrmParsersListDto> {
    let dir = resolve_srm_user_data_dir(user_data_dir)?;
    let config_path = dir.join(SRM_CONFIG_FILENAME);
    let (config_exists, existing) = load_user_configurations(&config_path)?;

    let mut parsers = Vec::new();
    let mut external_parsers_count = 0usize;

    for item in &existing {
        if !is_memcard_parser(item) {
            external_parsers_count += 1;
            continue;
        }
        let Some(obj) = item.as_object() else {
            external_parsers_count += 1;
            continue;
        };
        let parser_id = json_parser_id(obj).unwrap_or_default();
        let config_title = obj
            .get("configTitle")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .trim()
            .to_string();
        let rom_directory = obj
            .get("romDirectory")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .trim()
            .to_string();
        let compat_tool_name = obj
            .get("compatToolName")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .trim()
            .to_string();
        let disabled = obj
            .get("disabled")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let directory_exists = !rom_directory.is_empty() && Path::new(&rom_directory).is_dir();

        let parser_kind = infer_parser_kind(obj);
        parsers.push(SrmParserEntryDto {
            parser_id,
            config_title,
            rom_directory,
            parser_kind,
            compat_tool_name,
            disabled,
            directory_exists,
        });
    }

    Ok(SrmParsersListDto {
        config_path: config_path.to_string_lossy().into_owned(),
        config_exists,
        srm_running: is_srm_running(),
        parsers,
        external_parsers_count,
    })
}

struct MergedParsersPlan {
    action: String,
    parser_title: String,
    configs: Vec<Value>,
    lines: Vec<ParserDiffLineDto>,
    parsers_count: usize,
    created_count: usize,
    updated_count: usize,
    removed_count: usize,
    unchanged_count: usize,
}

fn build_single_legacy_plan(existing: &[Value]) -> AppResult<MergedParsersPlan> {
    let mut template = parse_preset_template()?;
    let title = template
        .get("configTitle")
        .and_then(Value::as_str)
        .ok_or_else(|| DomainError::Unexpected("Preset SRM sem campo configTitle.".into()))?
        .to_string();

    let matches: Vec<usize> = existing
        .iter()
        .enumerate()
        .filter_map(|(idx, item)| {
            let obj = item.as_object()?;
            let item_title = obj.get("configTitle").and_then(Value::as_str).unwrap_or("");
            let is_match = item_title == title
                || json_parser_id(obj).as_deref() == Some(DEFAULT_MEMCARD_PARSER_ID);
            is_match.then_some(idx)
        })
        .collect();

    if matches.len() > 1 {
        return Err(DomainError::Conflict(format!(
            "Há {} parsers chamados '{title}'; remova a duplicata manualmente e tente novamente.",
            matches.len()
        )));
    }

    let mut configs = existing.to_vec();
    let mut lines = Vec::new();
    let (action, created_count, updated_count) = if let Some(&idx) = matches.first() {
        let current = configs[idx]
            .as_object()
            .ok_or_else(|| DomainError::Validation("Parser existente inválido.".into()))?;

        if let Some(existing_id) = current
            .get("parserId")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
        {
            template.insert("parserId".into(), Value::String(existing_id.to_string()));
        }
        if let Some(existing_rom_dir) = current
            .get("romDirectory")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
        {
            template.insert(
                "romDirectory".into(),
                Value::String(existing_rom_dir.to_string()),
            );
        }

        for field in DIFF_FIELDS {
            let old_val = current.get(*field);
            let new_val = template.get(*field);
            if old_val == new_val {
                lines.push(ParserDiffLineDto {
                    op: "=".into(),
                    field: (*field).into(),
                    detail: format_value_brief(new_val),
                });
            } else {
                lines.push(ParserDiffLineDto {
                    op: "~".into(),
                    field: (*field).into(),
                    detail: format!(
                        "{} -> {}",
                        format_value_brief(old_val),
                        format_value_brief(new_val)
                    ),
                });
            }
        }

        let other_count = configs.len().saturating_sub(1);
        if other_count > 0 {
            lines.push(ParserDiffLineDto {
                op: "=".into(),
                field: "outrosParsers".into(),
                detail: format!("{other_count} parser(s) existente(s) preservado(s)"),
            });
        }

        configs[idx] = Value::Object(template);
        ("update".to_string(), 0, 1)
    } else {
        for field in DIFF_FIELDS {
            lines.push(ParserDiffLineDto {
                op: "+".into(),
                field: (*field).into(),
                detail: format_value_brief(template.get(*field)),
            });
        }
        if !configs.is_empty() {
            lines.push(ParserDiffLineDto {
                op: "=".into(),
                field: "outrosParsers".into(),
                detail: format!("{} parser(s) existente(s) preservado(s)", configs.len()),
            });
        }
        configs.push(Value::Object(template));
        ("create".to_string(), 1, 0)
    };

    Ok(MergedParsersPlan {
        action,
        parser_title: title,
        configs,
        lines,
        parsers_count: 1,
        created_count,
        updated_count,
        removed_count: 0,
        unchanged_count: 0,
    })
}

fn find_unclaimed_memcard_match(
    existing: &[Value],
    memcard_indices: &[usize],
    claimed: &BTreeSet<usize>,
    spec: &NormalizedSpec,
) -> Option<usize> {
    if let Some(target_id) = spec.parser_id.as_deref() {
        if let Some(&idx) = memcard_indices.iter().find(|&&idx| {
            !claimed.contains(&idx)
                && existing[idx]
                    .as_object()
                    .and_then(json_parser_id)
                    .as_deref()
                    == Some(target_id)
        }) {
            return Some(idx);
        }
    }
    memcard_indices
        .iter()
        .find(|&&idx| {
            !claimed.contains(&idx)
                && existing[idx]
                    .get("configTitle")
                    .and_then(Value::as_str)
                    .is_some_and(|t| t == spec.config_title)
        })
        .copied()
}

fn apply_spec_to_template(
    mut template: Map<String, Value>,
    spec: &NormalizedSpec,
    parser_id: String,
    disabled: bool,
    existing_categories: Option<&Value>,
    existing_compat_tool: Option<&str>,
) -> Map<String, Value> {
    template.insert("configTitle".into(), Value::String(spec.config_title.clone()));
    template.insert(
        "romDirectory".into(),
        Value::String(spec.rom_directory.clone()),
    );
    template.insert("parserId".into(), Value::String(parser_id));
    template.insert("disabled".into(), Value::Bool(disabled));
    if spec.parser_kind == "switch_recomp" {
        template.insert("compatToolName".into(), Value::String(String::new()));
    } else if let Some(ref tool) = spec.compat_tool_name {
        template.insert("compatToolName".into(), Value::String(tool.clone()));
    } else if let Some(existing_tool) = existing_compat_tool {
        template.insert(
            "compatToolName".into(),
            Value::String(existing_tool.trim().to_string()),
        );
    }
    if let Some(categories) = existing_categories {
        if categories.as_array().is_some_and(|arr| !arr.is_empty()) {
            template.insert("steamCategories".into(), categories.clone());
        }
    }
    template
}

fn build_multi_parsers_plan(
    existing: &[Value],
    raw_specs: &[SrmParserSpecDto],
) -> AppResult<MergedParsersPlan> {
    let base_template = parse_preset_template()?;
    let default_title = base_template
        .get("configTitle")
        .and_then(Value::as_str)
        .ok_or_else(|| DomainError::Unexpected("Preset SRM sem campo configTitle.".into()))?
        .to_string();

    let mut memcard_indices = Vec::new();
    let mut external_titles_lower = BTreeSet::new();
    let mut used_ids = BTreeSet::new();

    for (idx, item) in existing.iter().enumerate() {
        if let Some(id) = item.as_object().and_then(json_parser_id) {
            used_ids.insert(id);
        }
        if is_memcard_parser(item) {
            memcard_indices.push(idx);
        } else if let Some(title) = item.get("configTitle").and_then(Value::as_str) {
            external_titles_lower.insert(title.trim().to_lowercase());
        }
    }

    let specs = validate_and_normalize_specs(raw_specs, &external_titles_lower)?;
    let external_parsers_count = existing.len().saturating_sub(memcard_indices.len());

    let mut claimed = BTreeSet::new();
    let mut replacements: BTreeMap<usize, Value> = BTreeMap::new();
    let mut additions: Vec<Value> = Vec::new();
    let mut lines = Vec::new();
    let mut created_count = 0usize;
    let mut updated_count = 0usize;
    let mut unchanged_count = 0usize;

    for spec in &specs {
        let spec_template = parse_preset_template_for_kind(&spec.parser_kind)?;
        if let Some(idx) = find_unclaimed_memcard_match(existing, &memcard_indices, &claimed, spec) {
            claimed.insert(idx);
            let current = existing[idx]
                .as_object()
                .ok_or_else(|| DomainError::Validation("Parser existente inválido.".into()))?;
            let existing_id = json_parser_id(current);
            let parser_id = existing_id.unwrap_or_else(|| {
                let generated = generate_unique_parser_id(
                    &spec.config_title,
                    &spec.rom_directory,
                    &default_title,
                    &used_ids,
                );
                used_ids.insert(generated.clone());
                generated
            });
            let disabled = spec
                .disabled
                .or_else(|| current.get("disabled").and_then(Value::as_bool))
                .unwrap_or(false);
            let existing_compat_tool = current.get("compatToolName").and_then(Value::as_str);
            let candidate = apply_spec_to_template(
                spec_template,
                spec,
                parser_id,
                disabled,
                current.get("steamCategories"),
                existing_compat_tool,
            );

            let mut changed_fields = Vec::new();
            for field in DIFF_FIELDS {
                let old_val = current.get(*field);
                let new_val = candidate.get(*field);
                if old_val != new_val {
                    changed_fields.push((
                        (*field).to_string(),
                        format_value_brief(old_val),
                        format_value_brief(new_val),
                    ));
                }
            }

            if changed_fields.is_empty() {
                unchanged_count += 1;
                replacements.insert(idx, existing[idx].clone());
                lines.push(ParserDiffLineDto {
                    op: "=".into(),
                    field: format!("[{}]", spec.config_title),
                    detail: format!(
                        "sem alterações ({})",
                        if spec.rom_directory.is_empty() {
                            "<vazio>"
                        } else {
                            &spec.rom_directory
                        }
                    ),
                });
            } else {
                updated_count += 1;
                replacements.insert(idx, Value::Object(candidate));
                for (field, old_brief, new_brief) in changed_fields {
                    lines.push(ParserDiffLineDto {
                        op: "~".into(),
                        field: format!("[{}] {field}", spec.config_title),
                        detail: format!("{old_brief} -> {new_brief}"),
                    });
                }
            }
        } else {
            let parser_id = generate_unique_parser_id(
                &spec.config_title,
                &spec.rom_directory,
                &default_title,
                &used_ids,
            );
            used_ids.insert(parser_id.clone());
            let disabled = spec.disabled.unwrap_or(false);
            let created = apply_spec_to_template(
                spec_template,
                spec,
                parser_id,
                disabled,
                None,
                None,
            );
            created_count += 1;
            for field in [
                "configTitle",
                "romDirectory",
                "parserId",
                "compatToolName",
                "disabled",
            ] {
                lines.push(ParserDiffLineDto {
                    op: "+".into(),
                    field: format!("[{}] {field}", spec.config_title),
                    detail: format_value_brief(created.get(field)),
                });
            }
            additions.push(Value::Object(created));
        }
    }

    let mut removed_set = BTreeSet::new();
    let mut removed_count = 0usize;
    for &idx in &memcard_indices {
        if !claimed.contains(&idx) {
            removed_set.insert(idx);
            removed_count += 1;
            let removed_title = format_value_brief(existing[idx].get("configTitle"));
            let removed_dir = format_value_brief(existing[idx].get("romDirectory"));
            lines.push(ParserDiffLineDto {
                op: "-".into(),
                field: format!("[{removed_title}]"),
                detail: format!("removido (romDirectory: {removed_dir})"),
            });
        }
    }

    let mut configs = Vec::with_capacity(existing.len() - removed_count + additions.len());
    for (idx, item) in existing.iter().enumerate() {
        if removed_set.contains(&idx) {
            continue;
        }
        if let Some(replaced) = replacements.remove(&idx) {
            configs.push(replaced);
        } else {
            configs.push(item.clone());
        }
    }
    configs.extend(additions);

    if external_parsers_count > 0 {
        lines.push(ParserDiffLineDto {
            op: "=".into(),
            field: "outrosParsers".into(),
            detail: format!("{external_parsers_count} parser(s) externo(s) preservado(s)"),
        });
    }

    let action = match (created_count, updated_count, removed_count) {
        (0, 0, 0) => "noop",
        (c, 0, 0) if c > 0 => "create",
        (0, u, 0) if u > 0 => "update",
        _ => "sync",
    }
    .to_string();

    let parsers_count = specs.len();
    let parser_title = if parsers_count == 1 {
        specs[0].config_title.clone()
    } else {
        format!("{parsers_count} parsers MemCard")
    };

    Ok(MergedParsersPlan {
        action,
        parser_title,
        configs,
        lines,
        parsers_count,
        created_count,
        updated_count,
        removed_count,
        unchanged_count,
    })
}

fn build_merged_parsers_plan(
    existing: &[Value],
    specs: Option<&[SrmParserSpecDto]>,
) -> AppResult<MergedParsersPlan> {
    match specs {
        None => build_single_legacy_plan(existing),
        Some(list) => build_multi_parsers_plan(existing, list),
    }
}

/// Gera a prévia (diff) dos parsers MemCard para o Steam ROM Manager sem alterar arquivos.
pub fn preview_parser_diff(
    user_data_dir: Option<&str>,
    specs: Option<&[SrmParserSpecDto]>,
) -> AppResult<ParserDiffDto> {
    let dir = resolve_srm_user_data_dir(user_data_dir)?;
    let config_path = dir.join(SRM_CONFIG_FILENAME);
    let (exists, existing) = load_user_configurations(&config_path)?;
    let plan = build_merged_parsers_plan(&existing, specs)?;
    let backup_preview_path = if exists {
        Some(
            next_backup_path(&config_path)
                .to_string_lossy()
                .into_owned(),
        )
    } else {
        None
    };

    Ok(ParserDiffDto {
        config_path: config_path.to_string_lossy().into_owned(),
        backup_preview_path,
        action: plan.action,
        parser_title: plan.parser_title,
        srm_running: is_srm_running(),
        lines: plan.lines,
        parsers_count: plan.parsers_count,
        created_count: plan.created_count,
        updated_count: plan.updated_count,
        removed_count: plan.removed_count,
        unchanged_count: plan.unchanged_count,
    })
}

/// Aplica os parsers MemCard ao `userConfigurations.json` com backup e escrita atômica.
pub fn apply_parser(
    user_data_dir: Option<&str>,
    specs: Option<&[SrmParserSpecDto]>,
    allow_when_running_for_test: bool,
) -> AppResult<ParserApplyResultDto> {
    if !allow_when_running_for_test && is_srm_running() {
        return Err(DomainError::SrmRunning(
            "O Steam ROM Manager está em execução. Feche-o antes de aplicar os parsers.".into(),
        ));
    }

    let dir = resolve_srm_user_data_dir(user_data_dir)?;
    let config_path = dir.join(SRM_CONFIG_FILENAME);
    let (exists, existing) = load_user_configurations(&config_path)?;
    let plan = build_merged_parsers_plan(&existing, specs)?;

    let mut existing_mode: Option<u32> = None;
    let backup_path = if exists {
        let meta = fs::symlink_metadata(&config_path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao inspecionar {}: {err}",
                config_path.display()
            ))
        })?;
        if meta.file_type().is_symlink() {
            return Err(DomainError::Validation(format!(
                "Links simbólicos não são permitidos em {}.",
                config_path.display()
            )));
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            existing_mode = Some(meta.permissions().mode() & 0o777);
        }
        let target = next_backup_path(&config_path);
        let original_file = File::open(&config_path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao abrir {} para backup: {err}",
                config_path.display()
            ))
        })?;
        let mut original_bytes = Vec::new();
        original_file
            .take(MAX_SRM_CONFIG_BYTES + 1)
            .read_to_end(&mut original_bytes)
            .map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao ler {} para backup: {err}",
                    config_path.display()
                ))
            })?;
        if original_bytes.len() as u64 > MAX_SRM_CONFIG_BYTES {
            return Err(DomainError::Validation(format!(
                "Arquivo {} excede o limite de 16 MiB.",
                config_path.display()
            )));
        }
        write_file_atomic(&target, &original_bytes, existing_mode)?;
        Some(target)
    } else {
        None
    };

    let mut serialized = serde_json::to_string_pretty(&plan.configs)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao serializar JSON: {err}")))?;
    serialized.push('\n');

    write_file_atomic(
        &config_path,
        serialized.as_bytes(),
        existing_mode.or(Some(0o644)),
    )?;

    Ok(ParserApplyResultDto {
        config_path: config_path.to_string_lossy().into_owned(),
        backup_path: backup_path.map(|p| p.to_string_lossy().into_owned()),
        action: plan.action,
        parser_title: plan.parser_title,
        parsers_count: plan.parsers_count,
        created_count: plan.created_count,
        updated_count: plan.updated_count,
        removed_count: plan.removed_count,
    })
}

fn resolve_initial_picker_dir(initial_dir: Option<&str>) -> Option<PathBuf> {
    initial_dir
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(expand_tilde)
        .filter(|p| p.is_dir())
}

/// Abre o seletor nativo de pastas no Linux via `zenity` ou `kdialog` sem shell.
pub async fn pick_game_directory(initial_dir: Option<&str>) -> AppResult<Option<String>> {
    let start_dir = resolve_initial_picker_dir(initial_dir);

    let mut cmd = if let Some(zenity) = pc_agent::find_host_binary("zenity") {
        let mut c = Command::new(zenity);
        c.args([
            "--file-selection",
            "--directory",
            "--title=Selecionar diretório de jogos (SRM)",
        ]);
        if let Some(dir) = &start_dir {
            let mut value = dir.to_string_lossy().into_owned();
            if !value.ends_with('/') {
                value.push('/');
            }
            c.arg(format!("--filename={value}"));
        }
        c
    } else if let Some(kdialog) = pc_agent::find_host_binary("kdialog") {
        let fallback_start = start_dir
            .or_else(|| std::env::var_os("HOME").map(PathBuf::from))
            .unwrap_or_else(|| PathBuf::from("/"));
        let mut c = Command::new(kdialog);
        c.arg("--getexistingdirectory")
            .arg(fallback_start)
            .args(["--title", "Selecionar diretório de jogos (SRM)"]);
        c
    } else {
        return Err(DomainError::NotFound(
            "Seletor gráfico de pastas (zenity ou kdialog) não encontrado. Informe o caminho manualmente."
                .into(),
        ));
    };

    pc_agent::sanitize_child_env(&mut cmd);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let output = cmd.output().await.map_err(|err| {
        DomainError::Unexpected(format!("Falha ao abrir seletor de pastas: {err}"))
    })?;

    match output.status.code() {
        Some(0) => {
            let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if selected.is_empty() {
                Ok(None)
            } else {
                Ok(Some(selected))
            }
        }
        Some(1) => Ok(None),
        code => {
            let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
            Err(DomainError::Unexpected(format!(
                "Seletor de pastas falhou (código {:?}): {}",
                code,
                if stderr.is_empty() {
                    "erro desconhecido"
                } else {
                    &stderr
                }
            )))
        }
    }
}

/// Abre o seletor nativo de arquivos no Linux via `zenity` ou `kdialog` sem shell.
pub async fn pick_save_file(initial_dir: Option<&str>) -> AppResult<Option<String>> {
    let start_dir = resolve_initial_picker_dir(initial_dir);

    let mut cmd = if let Some(zenity) = pc_agent::find_host_binary("zenity") {
        let mut c = Command::new(zenity);
        c.args(["--file-selection", "--title=Selecionar arquivo de save"]);
        if let Some(dir) = &start_dir {
            let mut value = dir.to_string_lossy().into_owned();
            if !value.ends_with('/') {
                value.push('/');
            }
            c.arg(format!("--filename={value}"));
        }
        c
    } else if let Some(kdialog) = pc_agent::find_host_binary("kdialog") {
        let fallback_start = start_dir
            .or_else(|| std::env::var_os("HOME").map(PathBuf::from))
            .unwrap_or_else(|| PathBuf::from("/"));
        let mut c = Command::new(kdialog);
        c.arg("--getopenfilename")
            .arg(fallback_start)
            .args(["--title", "Selecionar arquivo de save"]);
        c
    } else {
        return Err(DomainError::NotFound(
            "Seletor gráfico de arquivos (zenity ou kdialog) não encontrado. Informe o caminho manualmente."
                .into(),
        ));
    };

    pc_agent::sanitize_child_env(&mut cmd);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let output = cmd.output().await.map_err(|err| {
        DomainError::Unexpected(format!("Falha ao abrir seletor de arquivos: {err}"))
    })?;

    match output.status.code() {
        Some(0) => {
            let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if selected.is_empty() {
                Ok(None)
            } else {
                Ok(Some(selected))
            }
        }
        Some(1) => Ok(None),
        code => {
            let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
            Err(DomainError::Unexpected(format!(
                "Seletor de arquivos falhou (código {:?}): {}",
                code,
                if stderr.is_empty() {
                    "erro desconhecido"
                } else {
                    &stderr
                }
            )))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;

    fn read_configs(dir: &Path) -> Vec<Value> {
        let raw = fs::read_to_string(dir.join(SRM_CONFIG_FILENAME)).expect("read config");
        serde_json::from_str(&raw).expect("parse json")
    }

    #[test]
    fn parser_diff_create_then_update_preserves_fields_and_creates_backup() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();

        let create_diff = preview_parser_diff(Some(&user_data), None).expect("create diff");
        assert_eq!(create_diff.action, "create");
        assert!(create_diff.backup_preview_path.is_none());
        assert!(create_diff
            .lines
            .iter()
            .any(|l| l.op == "+" && l.field == "configTitle"));

        let applied = apply_parser(Some(&user_data), None, true).expect("apply create");
        assert_eq!(applied.action, "create");
        assert!(applied.backup_path.is_none());

        let cfg_path = dir.path().join(SRM_CONFIG_FILENAME);
        let mut parsed = read_configs(dir.path());
        parsed[0]["parserId"] = Value::String("custom-parser-id".into());
        parsed[0]["romDirectory"] = Value::String("/games/windows".into());
        parsed.push(serde_json::json!({
            "configTitle": "Outro Parser",
            "parserId": "other-99"
        }));
        fs::write(&cfg_path, serde_json::to_string_pretty(&parsed).unwrap()).unwrap();

        let update_diff = preview_parser_diff(Some(&user_data), None).expect("update diff");
        assert_eq!(update_diff.action, "update");
        assert!(update_diff.backup_preview_path.is_some());
        assert!(update_diff
            .lines
            .iter()
            .any(|l| l.field == "parserId" && l.op == "=" && l.detail == "custom-parser-id"));
        assert!(update_diff
            .lines
            .iter()
            .any(|l| l.field == "romDirectory" && l.op == "=" && l.detail == "/games/windows"));

        let updated = apply_parser(Some(&user_data), None, true).expect("apply update");
        assert_eq!(updated.action, "update");
        let backup = PathBuf::from(updated.backup_path.expect("backup must be created"));
        assert!(backup.is_file());

        let after = read_configs(dir.path());
        assert_eq!(after.len(), 2);
        assert_eq!(after[0]["parserId"], "custom-parser-id");
        assert_eq!(after[0]["romDirectory"], "/games/windows");
        assert_eq!(after[1]["configTitle"], "Outro Parser");
        assert_eq!(after[1]["parserId"], "other-99");
    }

    #[test]
    fn list_memcard_parsers_counts_external_and_checks_directory_exists() {
        let dir = tempfile::tempdir().expect("tempdir");
        let existing_games = dir.path().join("hydra-games");
        fs::create_dir_all(&existing_games).unwrap();
        let missing_games = dir.path().join("hd-desconectado");

        let cfg = serde_json::json!([
            {
                "configTitle": "MemCard — Windows (Proton)",
                "parserId": DEFAULT_MEMCARD_PARSER_ID,
                "romDirectory": existing_games.to_string_lossy(),
                "compatToolName": "proton_experimental",
                "disabled": false
            },
            {
                "configTitle": "RetroArch SNES",
                "parserId": "111222333444555666",
                "romDirectory": "/roms/snes"
            },
            {
                "configTitle": "memcard — HD Externo",
                "parserId": "999888777666555444",
                "romDirectory": missing_games.to_string_lossy(),
                "compatToolName": "proton_experimental",
                "disabled": true
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&cfg).unwrap(),
        )
        .unwrap();

        let listed =
            list_memcard_parsers(Some(&dir.path().to_string_lossy())).expect("list parsers");
        assert!(listed.config_exists);
        assert_eq!(listed.external_parsers_count, 1);
        assert_eq!(listed.parsers.len(), 2);
        assert!(listed.parsers[0].directory_exists);
        assert!(!listed.parsers[0].disabled);
        assert!(!listed.parsers[1].directory_exists);
        assert!(listed.parsers[1].disabled);
    }

    #[test]
    fn multi_parser_adds_second_drive_preserves_original_and_external_with_18_digit_id() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let mut first_parser = parse_preset_template().expect("preset");
        first_parser.insert(
            "romDirectory".into(),
            Value::String("/home/user/hydra-games".into()),
        );
        first_parser.insert(
            "steamCategories".into(),
            serde_json::json!(["Windows"]),
        );
        let existing = serde_json::json!([
            Value::Object(first_parser),
            {
                "configTitle": "Emulador PS2",
                "parserId": "555555555555555555",
                "romDirectory": "/roms/ps2"
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&existing).unwrap(),
        )
        .unwrap();

        let specs = vec![
            SrmParserSpecDto {
                parser_id: Some(DEFAULT_MEMCARD_PARSER_ID.into()),
                config_title: "MemCard — Windows (Proton)".into(),
                rom_directory: "/home/user/hydra-games/".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: Some(false),
            },
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — HD2".into(),
                rom_directory: "/mnt/hd2/games".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: Some(false),
            },
        ];

        let diff = preview_parser_diff(Some(&user_data), Some(&specs)).expect("preview");
        assert_eq!(diff.action, "create");
        assert_eq!(diff.parsers_count, 2);
        assert_eq!(diff.created_count, 1);
        assert_eq!(diff.updated_count, 0);
        assert_eq!(diff.removed_count, 0);
        assert_eq!(diff.unchanged_count, 1);
        assert_eq!(diff.parser_title, "2 parsers MemCard");

        let applied = apply_parser(Some(&user_data), Some(&specs), true).expect("apply");
        assert_eq!(applied.created_count, 1);
        assert!(applied.backup_path.is_some());

        let after = read_configs(dir.path());
        assert_eq!(after.len(), 3);
        assert_eq!(after[0]["parserId"], DEFAULT_MEMCARD_PARSER_ID);
        assert_eq!(after[0]["romDirectory"], "/home/user/hydra-games");
        assert_eq!(after[0]["steamCategories"], serde_json::json!(["Windows"]));
        assert_eq!(after[1]["configTitle"], "Emulador PS2");
        assert_eq!(after[1]["parserId"], "555555555555555555");
        assert_eq!(after[2]["configTitle"], "MemCard — HD2");
        assert_eq!(after[2]["romDirectory"], "/mnt/hd2/games");
        let new_id = after[2]["parserId"].as_str().expect("string parserId");
        assert_eq!(new_id.len(), 18);
        assert!(new_id.bytes().all(|b| b.is_ascii_digit()));
        assert_ne!(new_id, DEFAULT_MEMCARD_PARSER_ID);
    }

    #[test]
    fn multi_parser_renames_existing_parser_in_place_by_parser_id() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let specs_initial = vec![SrmParserSpecDto {
            parser_id: None,
            config_title: "MemCard — Principal".into(),
            rom_directory: "/home/user/hydra-games".into(),
            parser_kind: None,
            compat_tool_name: None,
                disabled: Some(false),
        }];
        apply_parser(Some(&user_data), Some(&specs_initial), true).expect("initial apply");
        let first_id = read_configs(dir.path())[0]["parserId"]
            .as_str()
            .unwrap()
            .to_string();

        let renamed = vec![SrmParserSpecDto {
            parser_id: Some(first_id.clone()),
            config_title: "MemCard — Hydra".into(),
            rom_directory: "/home/user/hydra-games".into(),
            parser_kind: None,
            compat_tool_name: None,
                disabled: Some(false),
        }];
        let diff = preview_parser_diff(Some(&user_data), Some(&renamed)).expect("rename diff");
        assert_eq!(diff.action, "update");
        assert_eq!(diff.updated_count, 1);
        assert_eq!(diff.created_count, 0);
        assert_eq!(diff.removed_count, 0);

        apply_parser(Some(&user_data), Some(&renamed), true).expect("rename apply");
        let after = read_configs(dir.path());
        assert_eq!(after.len(), 1);
        assert_eq!(after[0]["parserId"], first_id);
        assert_eq!(after[0]["configTitle"], "MemCard — Hydra");
    }

    #[test]
    fn multi_parser_removes_unclaimed_memcard_parser_and_preserves_external() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let initial = serde_json::json!([
            {
                "configTitle": "MemCard — Principal",
                "parserId": DEFAULT_MEMCARD_PARSER_ID,
                "romDirectory": "/home/user/hydra-games"
            },
            {
                "configTitle": "MemCard — Extra",
                "parserId": "222333444555666777",
                "romDirectory": "/mnt/extra/games"
            },
            {
                "configTitle": "Dolphin Wii",
                "parserId": "333444555666777888",
                "romDirectory": "/roms/wii"
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&initial).unwrap(),
        )
        .unwrap();

        let keep_one = vec![SrmParserSpecDto {
            parser_id: Some(DEFAULT_MEMCARD_PARSER_ID.into()),
            config_title: "MemCard — Principal".into(),
            rom_directory: "/home/user/hydra-games".into(),
            parser_kind: None,
            compat_tool_name: None,
                disabled: Some(false),
        }];
        let diff = preview_parser_diff(Some(&user_data), Some(&keep_one)).expect("remove diff");
        assert_eq!(diff.action, "sync");
        assert_eq!(diff.removed_count, 1);
        assert!(diff
            .lines
            .iter()
            .any(|l| l.op == "-" && l.field.contains("MemCard — Extra")));

        let applied = apply_parser(Some(&user_data), Some(&keep_one), true).expect("apply");
        assert_eq!(applied.removed_count, 1);
        let after = read_configs(dir.path());
        assert_eq!(after.len(), 2);
        assert_eq!(after[0]["configTitle"], "MemCard — Principal");
        assert_eq!(after[1]["configTitle"], "Dolphin Wii");
    }

    #[test]
    fn multi_parser_validations_reject_invalid_specs_and_expand_tilde() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let initial = serde_json::json!([
            {
                "configTitle": "MemCard — Já Existe",
                "parserId": "777777777777777777",
                "romDirectory": "/roms/other"
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&initial).unwrap(),
        )
        .unwrap();

        // Lista vazia
        let err = preview_parser_diff(Some(&user_data), Some(&[])).unwrap_err();
        assert_eq!(err.code(), ErrorCode::ValidationError);

        // Mais de 20 parsers
        let too_many: Vec<SrmParserSpecDto> = (0..=MAX_MEMCARD_PARSERS)
            .map(|i| SrmParserSpecDto {
                parser_id: None,
                config_title: format!("MemCard — Dir {i}"),
                rom_directory: format!("/mnt/hd{i}/games"),
                parser_kind: None,
                compat_tool_name: None,
                disabled: None,
            })
            .collect();
        assert_eq!(
            preview_parser_diff(Some(&user_data), Some(&too_many))
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );

        // Sem prefixo MemCard
        let no_prefix = vec![SrmParserSpecDto {
            parser_id: None,
            config_title: "Jogos HD2".into(),
            rom_directory: "/mnt/hd2/games".into(),
            parser_kind: None,
            compat_tool_name: None,
                disabled: None,
        }];
        assert_eq!(
            preview_parser_diff(Some(&user_data), Some(&no_prefix))
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );

        // Títulos duplicados (case-insensitive)
        let dup_titles = vec![
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — HD".into(),
                rom_directory: "/mnt/hd1/games".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: None,
            },
            SrmParserSpecDto {
                parser_id: None,
                config_title: "memcard — hd".into(),
                rom_directory: "/mnt/hd2/games".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: None,
            },
        ];
        assert_eq!(
            preview_parser_diff(Some(&user_data), Some(&dup_titles))
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );

        // Diretório duplicado
        let dup_dirs = vec![
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — A".into(),
                rom_directory: "/mnt/hd1/games".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: None,
            },
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — B".into(),
                rom_directory: "/mnt/hd1/games/".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: None,
            },
        ];
        assert_eq!(
            preview_parser_diff(Some(&user_data), Some(&dup_dirs))
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );

        // Caminho relativo e '..'
        for bad_dir in ["jogos/hd2", "/mnt/hd2/../etc"] {
            let specs = vec![SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — Bad".into(),
                rom_directory: bad_dir.into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: None,
            }];
            assert_eq!(
                preview_parser_diff(Some(&user_data), Some(&specs))
                    .unwrap_err()
                    .code(),
                ErrorCode::ValidationError
            );
        }

        // Colisão com parser externo (parser cujo título não começa com MemCard)
        let mut ext_titles = BTreeSet::new();
        ext_titles.insert("memcard — externo".to_string());
        let conflict_spec = vec![SrmParserSpecDto {
            parser_id: None,
            config_title: "MemCard — Externo".into(),
            rom_directory: "/mnt/hd2".into(),
            parser_kind: None,
            compat_tool_name: None,
                disabled: None,
        }];
        assert_eq!(
            validate_and_normalize_specs(&conflict_spec, &ext_titles)
                .err()
                .expect("conflict")
                .code(),
            ErrorCode::Conflict
        );

        // Expansão de tilde
        if let Some(home) = std::env::var_os("HOME") {
            let expected = PathBuf::from(home).join("hydra-games");
            let normalized =
                normalize_rom_directory("~/hydra-games/", "MemCard — Home").expect("tilde");
            assert_eq!(normalized, expected.to_string_lossy());
        }
    }

    #[test]
    fn parser_rejects_non_array_json() {
        let dir = tempfile::tempdir().expect("tempdir");
        fs::write(dir.path().join(SRM_CONFIG_FILENAME), r#"{"invalid": true}"#).unwrap();
        let err = preview_parser_diff(Some(&dir.path().to_string_lossy()), None)
            .expect_err("non-array must fail");
        assert_eq!(err.code(), ErrorCode::ValidationError);
    }

    #[test]
    fn numeric_parser_id_and_renamed_legacy_parser_are_supported() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let initial = serde_json::json!([
            {
                "configTitle": "Hydra Principal",
                "parserId": 179768919582479927_u64,
                "romDirectory": "/home/user/hydra-games",
                "disabled": false
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&initial).unwrap(),
        )
        .unwrap();

        let listed = list_memcard_parsers(Some(&user_data)).expect("list numeric id");
        assert_eq!(listed.parsers.len(), 1);
        assert_eq!(listed.parsers[0].parser_id, DEFAULT_MEMCARD_PARSER_ID);
        assert_eq!(listed.parsers[0].config_title, "Hydra Principal");
        assert_eq!(listed.external_parsers_count, 0);

        let specs = vec![
            SrmParserSpecDto {
                parser_id: Some(DEFAULT_MEMCARD_PARSER_ID.into()),
                config_title: "Hydra Principal".into(),
                rom_directory: "/home/user/hydra-games".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: Some(false),
            },
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — HD2".into(),
                rom_directory: "/mnt/hd2/games".into(),
                parser_kind: None,
                compat_tool_name: None,
                disabled: Some(false),
            },
        ];

        let diff = preview_parser_diff(Some(&user_data), Some(&specs)).expect("diff legacy rename");
        assert_eq!(diff.created_count, 1);

        apply_parser(Some(&user_data), Some(&specs), true).expect("apply legacy rename");
        let after = read_configs(dir.path());
        assert_eq!(after.len(), 2);
        assert_eq!(after[0]["parserId"], DEFAULT_MEMCARD_PARSER_ID);
        assert_eq!(after[0]["configTitle"], "Hydra Principal");
        assert_eq!(after[1]["configTitle"], "MemCard — HD2");
        assert_eq!(after[1]["romDirectory"], "/mnt/hd2/games");
    }

    #[test]
    fn switch_recomp_parser_coexists_with_windows_on_same_dir_and_round_trips() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let specs = vec![
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — Windows (Proton)".into(),
                rom_directory: "/mnt/hd500".into(),
                parser_kind: Some("windows".into()),
                compat_tool_name: None,
                disabled: Some(false),
            },
            SrmParserSpecDto {
                parser_id: None,
                config_title: "MemCard — Nativos / Recompilados".into(),
                rom_directory: "/mnt/hd500".into(),
                parser_kind: Some("switch_recomp".into()),
                compat_tool_name: None,
                disabled: Some(false),
            },
        ];

        let diff = preview_parser_diff(Some(&user_data), Some(&specs)).expect("preview");
        assert_eq!(diff.created_count, 2);

        apply_parser(Some(&user_data), Some(&specs), true).expect("apply");
        let configs = read_configs(dir.path());
        assert_eq!(configs.len(), 2);
        assert_eq!(configs[0]["compatToolName"], "proton_experimental");
        assert_eq!(configs[1]["compatToolName"], "");
        assert_eq!(configs[1]["executableArgs"], "--wrap-auto -- \"${filePath}\"");
        assert!(configs[1]["executable"]["path"]
            .as_str()
            .unwrap_or("")
            .contains("memcard-switch-sync"));

        let listed = list_memcard_parsers(Some(&user_data)).expect("list");
        assert_eq!(listed.parsers.len(), 2);
        assert_eq!(listed.parsers[0].parser_kind, "windows");
        assert_eq!(listed.parsers[1].parser_kind, "switch_recomp");
    }

    #[test]
    fn parser_kind_aliases_and_legacy_default_id_upgrade_in_place() {
        assert_eq!(normalize_parser_kind(Some("recomp")).unwrap(), "switch_recomp");
        assert_eq!(normalize_parser_kind(Some("native")).unwrap(), "switch_recomp");
        assert_eq!(normalize_parser_kind(Some("windows")).unwrap(), "windows");

        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let existing = serde_json::json!([
            {
                "configTitle": "MemCard — Jogos Windows",
                "parserId": DEFAULT_MEMCARD_PARSER_ID,
                "romDirectory": "/games/windows",
                "compatToolName": "proton_experimental"
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&existing).unwrap(),
        )
        .unwrap();

        let applied = apply_parser(Some(&user_data), None, true).expect("legacy upgrade");
        assert_eq!(applied.action, "update");
        let configs = read_configs(dir.path());
        assert_eq!(configs.len(), 1);
        assert_eq!(configs[0]["configTitle"], "MemCard — Windows (Proton)");
        assert_eq!(configs[0]["parserId"], DEFAULT_MEMCARD_PARSER_ID);
        assert_eq!(configs[0]["romDirectory"], "/games/windows");
    }

    #[test]
    fn infer_recomp_parser_even_when_compat_tool_was_set_and_clears_on_apply() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let existing = serde_json::json!([
            {
                "configTitle": "MemCard — hd500 (Recomps)",
                "parserId": "999888777666555444",
                "romDirectory": "/home/u/hd500/MemCardLibrary/recomps",
                "compatToolName": "proton_experimental",
                "disabled": false
            }
        ]);
        fs::write(
            dir.path().join(SRM_CONFIG_FILENAME),
            serde_json::to_string_pretty(&existing).unwrap(),
        )
        .unwrap();

        let listed = list_memcard_parsers(Some(&user_data)).expect("list");
        assert_eq!(listed.parsers.len(), 1);
        assert_eq!(listed.parsers[0].parser_kind, "switch_recomp");

        let specs = vec![SrmParserSpecDto {
            parser_id: Some("999888777666555444".into()),
            config_title: "MemCard — hd500 (Recomps)".into(),
            rom_directory: "/home/u/hd500/MemCardLibrary/recomps".into(),
            parser_kind: Some("switch_recomp".into()),
            compat_tool_name: Some("custom_proton".into()),
            disabled: Some(false),
        }];
        apply_parser(Some(&user_data), Some(&specs), true).expect("apply");
        let configs = read_configs(dir.path());
        assert_eq!(configs.len(), 1);
        assert_eq!(configs[0]["compatToolName"], "");
    }

    #[test]
    fn windows_parser_sets_custom_or_steam_default_proton_tool() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();
        let specs = vec![SrmParserSpecDto {
            parser_id: None,
            config_title: "MemCard — Custom".into(),
            rom_directory: "/games/win".into(),
            parser_kind: Some("windows".into()),
            compat_tool_name: Some("custom_proton_tool".into()),
            disabled: Some(false),
        }];
        apply_parser(Some(&user_data), Some(&specs), true).expect("apply custom");
        let configs = read_configs(dir.path());
        assert_eq!(configs[0]["compatToolName"], "custom_proton_tool");

        let specs_empty = vec![SrmParserSpecDto {
            parser_id: Some(configs[0]["parserId"].as_str().unwrap().to_string()),
            config_title: "MemCard — Custom".into(),
            rom_directory: "/games/win".into(),
            parser_kind: Some("windows".into()),
            compat_tool_name: Some(String::new()),
            disabled: Some(false),
        }];
        apply_parser(Some(&user_data), Some(&specs_empty), true).expect("apply steam default");
        let configs_after = read_configs(dir.path());
        assert_eq!(configs_after[0]["compatToolName"], "");
    }
}
