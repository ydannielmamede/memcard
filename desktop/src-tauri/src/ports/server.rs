use async_trait::async_trait;

use crate::domain::errors::AppResult;
use crate::domain::models::{
    BackgroundJobDto, ConflictsListDto, ConnectionTestResultDto, GameDetailDto, GamesPageDto,
    OverviewSnapshotDto, StorageSnapshotDto,
};

#[derive(Debug, Clone, Default)]
pub struct GamesQuery {
    pub query: Option<String>,
    pub platform: Option<String>,
    pub favorites_only: bool,
    pub page: i64,
    pub per_page: i64,
}

#[derive(Debug, Clone)]
pub struct ScanTriggerOptions {
    pub full: bool,
    pub notify: bool,
    pub prune: bool,
    pub fetch_covers: bool,
}

#[derive(Debug, Clone)]
pub struct ScanTriggerResult {
    pub accepted: bool,
    pub status: String,
    pub message: String,
}

/// Contrato do servidor pessoal MemCard (REST API v1 + healthz + scan).
#[async_trait]
pub trait MemCardServerPort: Send + Sync {
    async fn test_connection(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<ConnectionTestResultDto>;

    async fn fetch_overview(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<OverviewSnapshotDto>;

    async fn fetch_games(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        params: &GamesQuery,
    ) -> AppResult<GamesPageDto>;

    async fn fetch_game_detail(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
    ) -> AppResult<GameDetailDto>;

    async fn fetch_conflicts(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        status: &str,
    ) -> AppResult<ConflictsListDto>;

    async fn fetch_storage(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<StorageSnapshotDto>;

    async fn fetch_jobs(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<(bool, Vec<BackgroundJobDto>)>;

    async fn trigger_scan(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        options: &ScanTriggerOptions,
    ) -> AppResult<ScanTriggerResult>;
}
