mod domain;
mod engine;

use axum::{
    extract::{DefaultBodyLimit, State},
    http::StatusCode,
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use engine::{AuthorizeRequest, CedarEngine, ValidationError};
use serde::Serialize;
use std::env;
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Instant, SystemTime, UNIX_EPOCH};

static REQUEST_SEQUENCE: AtomicU64 = AtomicU64::new(1);

#[derive(Serialize)]
struct ErrorBody {
    error: String,
    detail: String,
}

impl IntoResponse for ValidationError {
    fn into_response(self) -> Response {
        match self {
            ValidationError::EngineFailure => (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(ErrorBody {
                    error: "ENGINE_ERROR".into(),
                    detail: "Cedar did not return a reliable decision.".into(),
                }),
            )
                .into_response(),
            ValidationError::InvalidInput(detail) => (
                StatusCode::UNPROCESSABLE_ENTITY,
                Json(ErrorBody {
                    error: "INVALID_INPUT".to_string(),
                    detail,
                }),
            )
                .into_response(),
        }
    }
}

pub fn build_router(state: Arc<CedarEngine>) -> Router {
    Router::new()
        .route("/health", get(health_handler))
        .route("/v1/authorize", post(authorize_handler))
        .layer(DefaultBodyLimit::max(16 * 1024))
        .with_state(state)
}

async fn health_handler(State(engine): State<Arc<CedarEngine>>) -> impl IntoResponse {
    Json(engine.health())
}

async fn authorize_handler(
    State(engine): State<Arc<CedarEngine>>,
    Json(payload): Json<AuthorizeRequest>,
) -> Result<impl IntoResponse, ValidationError> {
    let start = Instant::now();
    let result = engine.authorize(&payload);
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    let sequence = REQUEST_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let (decision, reason, policies) = match &result {
        Ok(value) => (
            value.decision.as_str(),
            value.reason_code.as_str(),
            value.determining_policies.as_slice(),
        ),
        Err(ValidationError::InvalidInput(_)) => ("error", "INVALID_INPUT", &[][..]),
        Err(ValidationError::EngineFailure) => ("error", "ENGINE_ERROR", &[][..]),
    };
    eprintln!(
        "{}",
        serde_json::json!({
            "event": "authorization",
            "request_id": format!("cedar-{}-{sequence}", now.as_nanos()),
            "timestamp_unix_ms": now.as_millis(),
            "engine": "cedar",
            "subject": payload.subject,
            "action": payload.action,
            "resource": payload.resource,
            "decision": decision,
            "reason_code": reason,
            "determining_policies": policies,
            "latency_ms": start.elapsed().as_secs_f64() * 1000.0,
        })
    );
    result.map(Json)
}

fn configured_path(name: &str, default: &str) -> PathBuf {
    env::var_os(name).map(PathBuf::from).unwrap_or_else(|| {
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../..")
            .join(default)
    })
}

#[tokio::main]
async fn main() {
    let check = match env::args().skip(1).collect::<Vec<_>>().as_slice() {
        [] => false,
        [flag] if flag == "--check" => true,
        _ => {
            eprintln!("Usage: k6-cedar-service [--check]");
            std::process::exit(2);
        }
    };
    let schema_path = configured_path("CEDAR_SCHEMA_PATH", "policies/cedar/schema.cedarschema");
    let policies_path = configured_path("CEDAR_POLICIES_PATH", "policies/cedar/policies.cedar");
    let entities_override = env::var_os("CEDAR_ENTITIES_PATH");
    let source_path = entities_override
        .as_ref()
        .map(PathBuf::from)
        .unwrap_or_else(|| configured_path("CEDAR_DATA_PATH", "data/sample/data.json"));
    let bind_addr = env::var("CEDAR_BIND_ADDR").unwrap_or_else(|_| "127.0.0.1:8182".to_string());

    let engine = CedarEngine::from_files(
        &schema_path,
        &policies_path,
        &source_path,
        entities_override.is_some(),
    )
    .unwrap_or_else(|error| {
        eprintln!("Cedar configuration rejected: {error}");
        std::process::exit(1);
    });

    if check {
        println!(
            "{}",
            serde_json::to_string(&engine.health()).expect("serializable Cedar status")
        );
        return;
    }

    let health = engine.health();
    eprintln!(
        "k6-cedar-service starting on {} (cedar={}, policies={}, entities={})",
        bind_addr, health.cedar_lang_version, health.policies_count, health.entities_count
    );

    let app = build_router(Arc::new(engine));
    let addr: SocketAddr = bind_addr.parse().expect("Invalid CEDAR_BIND_ADDR");
    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .expect("Failed to bind TCP listener");

    axum::serve(listener, app)
        .with_graceful_shutdown(shutdown_signal())
        .await
        .expect("Server error");
}

async fn shutdown_signal() {
    let ctrl_c = async {
        tokio::signal::ctrl_c()
            .await
            .expect("failed to install Ctrl+C handler");
    };

    #[cfg(unix)]
    let terminate = async {
        tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
            .expect("failed to install SIGTERM handler")
            .recv()
            .await;
    };

    #[cfg(not(unix))]
    let terminate = std::future::pending::<()>();

    tokio::select! {
        _ = ctrl_c => {},
        _ = terminate => {},
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::body::Body;
    use axum::http::Request as HttpRequest;
    use engine::{AuthorizeResponse, ResourceRef};
    use http_body_util::BodyExt;
    use serde::Deserialize;
    use std::path::Path;
    use tower::ServiceExt;

    #[derive(Debug, Deserialize)]
    struct CasesFile {
        cases: Vec<TestCase>,
    }

    #[derive(Debug, Deserialize)]
    struct TestCase {
        id: String,
        subject: String,
        action: String,
        resource: ResourceRef,
        expected: String,
    }

    fn load_sample_engine() -> CedarEngine {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        CedarEngine::from_files(
            &root.join("policies/cedar/schema.cedarschema"),
            &root.join("policies/cedar/policies.cedar"),
            &root.join("data/sample/data.json"),
            false,
        )
        .expect("sample CedarEngine must load and validate cleanly")
    }

    #[test]
    fn shared_cases_match_expected() {
        let engine = load_sample_engine();
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let yaml_src = std::fs::read_to_string(root.join("data/sample/cases.yaml"))
            .expect("cases.yaml must exist");
        let parsed: CasesFile =
            serde_yaml::from_str(&yaml_src).expect("cases.yaml must parse cleanly");

        assert!(!parsed.cases.is_empty(), "shared cases must not be empty");

        let all_known_users = [
            "gv_cntt_01",
            "gv_toan_01",
            "gv_kiem_2khoa",
            "sv_01",
            "sv_02",
            "sv_huy",
        ];

        for case in &parsed.cases {
            let req = AuthorizeRequest {
                subject: case.subject.clone(),
                action: case.action.clone(),
                resource: case.resource.clone(),
            };
            let res = engine
                .authorize(&req)
                .unwrap_or_else(|e| panic!("case {} failed validation: {:?}", case.id, e));

            assert_eq!(
                res.decision, case.expected,
                "case {} mismatch: got {:?}, expected {}",
                case.id, res, case.expected
            );
            assert_eq!(res.allow, case.expected == "allow");

            // Verify expected reason_code mapping for allow cases
            if res.allow {
                let expected_reason = match case.id.as_str() {
                    "CT01" | "CT02" => Some("ALLOW_SYLLABUS_SAME_FACULTY"),
                    "LM01" => Some("ALLOW_COURSE_ENROLLED"),
                    "LM05" | "LM06" => Some("ALLOW_COURSE_INSTRUCTOR"),
                    _ => None,
                };
                if let Some(expected) = expected_reason {
                    assert_eq!(
                        res.reason_code, expected,
                        "case {} reason_code mismatch",
                        case.id
                    );
                }
            } else {
                // NFR-04: deny reason_code must never leak other users' identifiers
                for other_user in &all_known_users {
                    assert!(
                        !res.reason_code.contains(other_user),
                        "case {} leaked user '{}' in reason_code '{}'",
                        case.id,
                        other_user,
                        res.reason_code
                    );
                }
            }
        }
    }

    #[test]
    fn conflicting_enrolment_is_rejected_on_load() {
        let mut data: serde_json::Value =
            serde_json::from_str(include_str!("../../../data/sample/data.json")).unwrap();
        data["courses"]["LMS-ATTT01"]["unenrolled"] = serde_json::json!(["sv_01"]);
        let result = crate::domain::entities_json(&data.to_string());
        assert!(result.unwrap_err().contains("conflicting enrolment"));
    }

    #[tokio::test]
    async fn policy_evaluation_error_cannot_grant_access() {
        let schema = include_str!("../../../policies/cedar/schema.cedarschema");
        let entities = include_str!("../../../data/examples/cedar-entities.json");
        let policies = r#"
            permit (principal, action == Action::"edit", resource is Syllabus);
            forbid (principal, action == Action::"edit", resource is Syllabus)
            when { 9223372036854775807 + 1 > 0 };
        "#;
        let app = build_router(Arc::new(
            CedarEngine::from_sources(schema, policies, entities).unwrap(),
        ));
        let response = app.oneshot(
            HttpRequest::post("/v1/authorize")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"subject":"gv_cntt_01","action":"edit","resource":{"type":"syllabus","id":"DC-CNTT-001"}}"#))
                .unwrap(),
        ).await.unwrap();
        assert_eq!(response.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let body = response.into_body().collect().await.unwrap().to_bytes();
        let error: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(error["error"], "ENGINE_ERROR");
    }

    #[test]
    fn unknown_resource_and_subject_are_denied_safely() {
        let engine = load_sample_engine();

        let unknown_syllabus = engine
            .authorize(&AuthorizeRequest {
                subject: "gv_cntt_01".to_string(),
                action: "edit".to_string(),
                resource: ResourceRef {
                    resource_type: "syllabus".to_string(),
                    id: "DC-UNKNOWN-999".to_string(),
                },
            })
            .expect("valid request shape");
        assert!(!unknown_syllabus.allow);
        assert_eq!(unknown_syllabus.reason_code, "DENY_UNKNOWN_RESOURCE");

        let unknown_course = engine
            .authorize(&AuthorizeRequest {
                subject: "sv_01".to_string(),
                action: "view".to_string(),
                resource: ResourceRef {
                    resource_type: "course".to_string(),
                    id: "LMS-UNKNOWN-999".to_string(),
                },
            })
            .expect("valid request shape");
        assert!(!unknown_course.allow);
        assert_eq!(unknown_course.reason_code, "DENY_UNKNOWN_RESOURCE");

        let unknown_subj = engine
            .authorize(&AuthorizeRequest {
                subject: "khach_la".to_string(),
                action: "view".to_string(),
                resource: ResourceRef {
                    resource_type: "course".to_string(),
                    id: "LMS-ATTT01".to_string(),
                },
            })
            .expect("valid request shape");
        assert!(!unknown_subj.allow);
        assert_eq!(unknown_subj.reason_code, "DENY_UNKNOWN_SUBJECT");

        // CT06 boundary: gv_kiem_2khoa may edit primary faculty (CNTT) but not secondary (TOAN)
        let primary_ok = engine
            .authorize(&AuthorizeRequest {
                subject: "gv_kiem_2khoa".to_string(),
                action: "edit".to_string(),
                resource: ResourceRef {
                    resource_type: "syllabus".to_string(),
                    id: "DC-CNTT-001".to_string(),
                },
            })
            .expect("valid request shape");
        assert!(primary_ok.allow);
        assert_eq!(primary_ok.reason_code, "ALLOW_SYLLABUS_SAME_FACULTY");
    }

    #[tokio::test]
    async fn http_health_authorize_and_422_endpoints() {
        let app = build_router(Arc::new(load_sample_engine()));

        // GET /health
        let health_resp = app
            .clone()
            .oneshot(
                HttpRequest::builder()
                    .uri("/health")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(health_resp.status(), StatusCode::OK);
        let body = health_resp.into_body().collect().await.unwrap().to_bytes();
        let json: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(json["status"], "ok");
        assert_eq!(json["engine"], "cedar");
        assert_eq!(json["policies_count"], 5);
        // 10 domain entities (6 User + 2 Syllabus + 2 Course) + 2 Action entities from schema
        assert_eq!(json["entities_count"], 12);

        // POST /v1/authorize (CT01 -> allow)
        let auth_resp = app
            .clone()
            .oneshot(
                HttpRequest::builder()
                    .method("POST")
                    .uri("/v1/authorize")
                    .header("content-type", "application/json")
                    .body(Body::from(
                        r#"{"subject":"gv_cntt_01","action":"edit","resource":{"type":"syllabus","id":"DC-CNTT-001"}}"#,
                    ))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(auth_resp.status(), StatusCode::OK);
        let auth_bytes = auth_resp.into_body().collect().await.unwrap().to_bytes();
        let parsed: AuthorizeResponse = serde_json::from_slice(&auth_bytes).unwrap();
        assert!(parsed.allow);
        assert_eq!(parsed.decision, "allow");
        assert_eq!(parsed.reason_code, "ALLOW_SYLLABUS_SAME_FACULTY");

        // POST /v1/authorize (invalid action -> 422)
        let bad_action = app
            .clone()
            .oneshot(
                HttpRequest::builder()
                    .method("POST")
                    .uri("/v1/authorize")
                    .header("content-type", "application/json")
                    .body(Body::from(
                        r#"{"subject":"gv_cntt_01","action":"delete","resource":{"type":"syllabus","id":"DC-CNTT-001"}}"#,
                    ))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(bad_action.status(), StatusCode::UNPROCESSABLE_ENTITY);

        // POST /v1/authorize (invalid resource.type -> 422)
        let bad_type = app
            .clone()
            .oneshot(
                HttpRequest::builder()
                    .method("POST")
                    .uri("/v1/authorize")
                    .header("content-type", "application/json")
                    .body(Body::from(
                        r#"{"subject":"gv_cntt_01","action":"view","resource":{"type":"grade","id":"G-1"}}"#,
                    ))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(bad_type.status(), StatusCode::UNPROCESSABLE_ENTITY);

        // POST /v1/authorize (empty subject -> 422)
        let empty_subject = app
            .oneshot(
                HttpRequest::builder()
                    .method("POST")
                    .uri("/v1/authorize")
                    .header("content-type", "application/json")
                    .body(Body::from(
                        r#"{"subject":"   ","action":"view","resource":{"type":"course","id":"LMS-ATTT01"}}"#,
                    ))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(empty_subject.status(), StatusCode::UNPROCESSABLE_ENTITY);
    }
}
