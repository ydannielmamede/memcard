//! Decide only from verified save-set contents. Missing and explicitly deleted differ.
#[derive(Debug, PartialEq, Eq)]
pub enum Decision {
    Defer,
    Wait,
    Confirm,
    Apply,
    Publish,
    Conflict,
}

pub fn decide(
    base: Option<&str>,
    local: Option<&str>,
    remote: Option<&str>,
    readable: bool,
    same_binding: bool,
    playing: bool,
) -> Decision {
    use Decision::*;
    if !readable || !same_binding || playing {
        return Defer;
    }
    if local.is_none() || remote.is_none() {
        if base.is_some() || local.or(remote) == Some("deleted") {
            return Defer;
        }
        if local == remote {
            return Wait;
        }
    }
    if local == remote {
        Confirm
    } else if base == Some("deleted") {
        Conflict
    } else if local == base {
        Apply
    } else if remote == base {
        Publish
    } else {
        Conflict
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_decisions() {
        let cases: Vec<serde_json::Value> = serde_json::from_str(include_str!(
            "../../../../android/app/src/test/resources/save_set_decisions.json"
        ))
        .unwrap();
        for row in cases {
            let result = decide(
                row["base"].as_str(),
                row["local"].as_str(),
                row["remote"].as_str(),
                row["readable"].as_bool().unwrap_or(true),
                row["same_binding"].as_bool().unwrap_or(true),
                row["playing"].as_bool().unwrap_or(false),
            );
            assert_eq!(
                format!("{result:?}").to_lowercase(),
                row["expect"].as_str().unwrap(),
                "{}",
                row["case"]
            );
        }
    }
}
