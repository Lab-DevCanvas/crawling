/**
 * openapi의 operationId -> SDK 이름·그룹 등록표. **생성기 둘이 같은 이 표를 본다.**
 *
 * 왜 따로 두는가: 함수 생성기와 문서 생성기가 각자 표를 들면, 이름을 하나 바꾸면서 한쪽만
 * 고치는 일이 생긴다 — 그러면 **문서가 존재하지 않는 함수를 안내하고** 아무것도 실패하지 않는다.
 */
export const OPERATION_NAMES = {
  // 계정·인증 — 토큰 보관·갱신·재시도는 생성물이 아니라 손으로 쓰는 클라이언트 계층이 맡는다
  // (docs/accounts-and-auth.md). 여기서 만드는 것은 "그 엔드포인트를 부르는 함수"까지다.
  log_in_auth__provider__login_post: { name: "logIn", group: "auth", withoutAuth: true },
  refresh_tokens_auth_refresh_post: { name: "refreshTokens", group: "auth", withoutAuth: true },
  log_out_auth_logout_post: { name: "logOut", group: "auth" },
  log_out_everywhere_auth_logout_all_post: { name: "logOutEverywhere", group: "auth" },
  // 브라우저가 **직접 방문해야** 하는 두 경로. 함수로 감싸지 않는다.
  //
  // 왜 감싸지 않는가: 둘은 성공할 때 리다이렉트를 돌려준다. `fetch`로 부르면 그 리다이렉트를
  // 따라가 제공자 도메인으로 요청이 나가고, 그쪽은 우리 출처를 허용하지 않으므로 실패한다 —
  // 즉 **부르면 반드시 실패하는 함수**가 생긴다. 쓸 수 없는 함수를 만들어 두면 누군가 그것을
  // 부르고, 실패 원인을 SDK에서 찾게 된다.
  //
  // 쓰는 법: 사용자를 `<baseUrl>/auth/google/start`로 **이동**시킨다(`location.assign` 등).
  // 로그인을 마치면 서버가 쿠키를 심고 정해진 화면으로 돌려보낸다.
  //
  // 다만 **주소는 만들어 준다**(`navigate`). 만들어 주지 않으면 부르는 쪽이 서버 주소와 경로를
  // 또 한 벌 들고 있어야 하고, 그 사본은 저장소의 주소 일치 검사가 볼 수 없는 곳에 있어 서버가
  // 경로를 바꿔도 **아무것도 실패하지 않는다.** 생성물로 두면 경로가 openapi에 묶인다.
  //
  // 콜백에는 표시를 달지 않는다 — 그 주소는 제공자가 브라우저를 보내는 곳이지, 프런트가
  // 스스로 찾아가는 곳이 아니다. 함수를 만들어 두면 누군가 그리로 보낸다.
  start_login_auth__provider__start_get: {
    browserOnly: true,
    navigate: { name: "signInUrl", group: "auth" },
  },
  finish_login_auth__provider__callback_get: { browserOnly: true },
  update_my_account_accounts_me_patch: { name: "updateMyAccount", group: "accounts" },
  delete_my_account_accounts_me_delete: { name: "deleteMyAccount", group: "accounts" },
  get_my_account_accounts_me_get: { name: "getMyAccount", group: "accounts" },
  get_my_home_accounts_me_home_get: { name: "getMyHome", group: "accounts" },
  get_my_profile_accounts_me_profile_get: { name: "getMyProfile", group: "accounts" },
  save_my_profile_accounts_me_profile_put: { name: "saveMyProfile", group: "accounts" },
  delete_my_profile_accounts_me_profile_delete: { name: "deleteMyProfile", group: "accounts" },
  get_fit_stats_accounts_fit_stats_get: { name: "getFitStats", group: "accounts" },
  count_fit_accounts_me_fit_counts_post: { name: "countFit", group: "accounts" },
  get_fit_history_accounts_me_fit_history_get: { name: "getFitHistory", group: "accounts" },
  record_fit_action_accounts_me_fit_history_post: { name: "recordFitAction", group: "accounts" },
  get_my_workspace_accounts_me_workspace_get: { name: "getMyWorkspace", group: "accounts" },
  save_my_workspace_accounts_me_workspace_put: { name: "saveMyWorkspace", group: "accounts" },
  interest_similarities_ai_interest_similarities_post: { name: "interestSimilarities", group: "ai" },
  search_ai_ai_search_post: { name: "searchAI", group: "ai" },
  health_health_get: { name: "getHealth", group: "health" },
  activity_calendar_activities_calendar_get: { name: "activityCalendar", group: "activities" },
  activity_home_activities_home_get: { name: "activityHome", group: "activities" },
  browse_activities_activities_browse_get: { name: "browseActivities", group: "activities" },
  list_categories_categories_get: { name: "listCategories", group: "activities" },
  list_activities_activities_get: { name: "listActivities", group: "activities" },
  search_activities_activities_search_get: { name: "searchActivities", group: "activities" },
  upsert_activity_activities_put: { name: "upsertActivity", group: "activities" },
  get_activity_activities__activity_id__get: { name: "getActivity", group: "activities" },
  delete_activity_activities__activity_id__delete: { name: "deleteActivity", group: "activities" },
  unmerge_activity_activities__activity_id__unmerge_post: { name: "unmergeActivity", group: "activities" },
  trigger_crawl_crawl_jobs_post: { name: "triggerCrawl", group: "crawlJobs" },
  get_crawl_job_crawl_jobs__job_id__get: { name: "getCrawlJob", group: "crawlJobs" },
  list_collection_failures_crawl_jobs_failures_get: { name: "listCollectionFailures", group: "crawlJobs" },
  list_raw_items_raw__source__get: { name: "listRawItems", group: "raw" },
  get_raw_item_raw__source___native_id__get: { name: "getRawItem", group: "raw" },
  delete_raw_item_raw__source___native_id__delete: { name: "deleteRawItem", group: "raw" },
  list_raw_item_versions_raw__source___native_id__versions_get: { name: "listRawItemVersions", group: "raw" },
  restore_raw_item_version_raw__source___native_id__restore__version__post: {
    name: "restoreRawItemVersion",
    group: "raw",
  },
  list_source_configs_source_configs_get: { name: "listSourceConfigs", group: "sourceConfigs" },
  get_source_config_source_configs__source_id__get: { name: "getSourceConfig", group: "sourceConfigs" },
  upsert_source_config_source_configs__source_id__put: { name: "upsertSourceConfig", group: "sourceConfigs" },
  update_policy_status_source_configs__source_id__policy_status_put: {
    name: "updateSourceConfigPolicyStatus",
    group: "sourceConfigs",
  },
  activate_source_source_configs__source_id__activate_post: { name: "activateSourceConfig", group: "sourceConfigs" },
  deactivate_source_source_configs__source_id__deactivate_post: {
    name: "deactivateSourceConfig",
    group: "sourceConfigs",
  },
  get_dashboard_sources_dashboard_sources_get: { name: "getDashboardSources", group: "dashboard" },
  get_metrics_summary_metrics_summary_get: { name: "getMetricsSummary", group: "metrics" },
  list_review_queue_activities_review_queue_get: { name: "listReviewQueueActivities", group: "activities" },
  update_publish_status_activities__activity_id__publish_status_patch: {
    name: "updateActivityPublishStatus",
    group: "activities",
  },
  // 마케팅 카드 그림. 이 경로를 **실제로 쓰는 쪽은 Meta**이고 SDK 사용자가 아니다 — 그래도
  // 이름을 등록하는 이유는, 공개 스펙에 있는 경로를 생성기가 추측으로 이름 짓게 두지 않기
  // 위해서다(그것이 이 목록이 존재하는 이유다).
  card_marketing_cards__name__get: { name: "getMarketingCard", group: "marketing" },
};
