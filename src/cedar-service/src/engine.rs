use cedar_policy::{
    Authorizer, Context, Decision, Entities, EntityId, EntityTypeName, EntityUid, PolicySet,
    Request, Schema, ValidationMode, Validator,
};
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::Path;
use std::str::FromStr;
use std::time::Instant;

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ResourceRef {
    #[serde(rename = "type")]
    pub resource_type: String,
    pub id: String,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct AuthorizeRequest {
    pub subject: String,
    pub action: String,
    pub resource: ResourceRef,
}

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct AuthorizeResponse {
    pub allow: bool,
    pub decision: String,
    pub reason_code: String,
    pub determining_policies: Vec<String>,
    pub engine_latency_ms: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct HealthResponse {
    pub status: String,
    pub engine: String,
    pub cedar_lang_version: String,
    pub policies_count: usize,
    pub entities_count: usize,
}

#[derive(Debug)]
pub enum ValidationError {
    InvalidInput(String),
    EngineFailure,
}

pub struct CedarEngine {
    authorizer: Authorizer,
    schema: Schema,
    policies: PolicySet,
    entities: Entities,
    policies_count: usize,
    entities_count: usize,
}

impl CedarEngine {
    pub fn from_files(
        schema_path: &Path,
        policies_path: &Path,
        source_path: &Path,
        raw_entities: bool,
    ) -> Result<Self, String> {
        let read = |path: &Path| {
            fs::read_to_string(path).map_err(|e| format!("Failed to read {}: {e}", path.display()))
        };
        let source = read(source_path)?;
        let entities = if raw_entities {
            source
        } else {
            crate::domain::entities_json(&source)?
        };
        Self::from_sources(&read(schema_path)?, &read(policies_path)?, &entities)
    }

    pub fn from_sources(
        schema_src: &str,
        policies_src: &str,
        entities_src: &str,
    ) -> Result<Self, String> {
        let (schema, _warnings) = Schema::from_cedarschema_str(schema_src)
            .map_err(|e| format!("Invalid Cedar schema: {}", e))?;

        let policies = PolicySet::from_str(policies_src)
            .map_err(|e| format!("Invalid Cedar policies: {}", e))?;

        let validator = Validator::new(schema.clone());
        let validation = validator.validate(&policies, ValidationMode::Strict);
        if !validation.validation_passed() {
            let errs: Vec<String> = validation
                .validation_errors()
                .map(|e| e.to_string())
                .collect();
            return Err(format!(
                "Cedar policy validation failed against schema: {}",
                errs.join("; ")
            ));
        }

        let entities = Entities::from_json_str(entities_src, Some(&schema))
            .map_err(|e| format!("Invalid Cedar entities JSON: {}", e))?;

        let policies_count = policies.policies().count();
        let entities_count = entities.iter().count();

        Ok(Self {
            authorizer: Authorizer::new(),
            schema,
            policies,
            entities,
            policies_count,
            entities_count,
        })
    }

    pub fn health(&self) -> HealthResponse {
        let lang_version = cedar_policy::get_lang_version();
        HealthResponse {
            status: "ok".to_string(),
            engine: "cedar".to_string(),
            cedar_lang_version: lang_version.to_string(),
            policies_count: self.policies_count,
            entities_count: self.entities_count,
        }
    }

    pub fn authorize(&self, req: &AuthorizeRequest) -> Result<AuthorizeResponse, ValidationError> {
        let subject_id = req.subject.trim();
        if subject_id.is_empty() {
            return Err(ValidationError::InvalidInput(
                "subject must not be empty".to_string(),
            ));
        }

        let resource_id = req.resource.id.trim();
        if resource_id.is_empty() {
            return Err(ValidationError::InvalidInput(
                "resource.id must not be empty".to_string(),
            ));
        }

        let action_name = match req.action.as_str() {
            "view" | "edit" => req.action.as_str(),
            other => {
                return Err(ValidationError::InvalidInput(format!(
                    "unsupported action '{}'; expected 'view' or 'edit'",
                    other
                )))
            }
        };

        let resource_type_name = match req.resource.resource_type.as_str() {
            "syllabus" => "Syllabus",
            "course" => "Course",
            other => {
                return Err(ValidationError::InvalidInput(format!(
                    "unsupported resource.type '{}'; expected 'syllabus' or 'course'",
                    other
                )))
            }
        };

        let principal_uid = EntityUid::from_type_name_and_id(
            EntityTypeName::from_str("User").expect("valid User type"),
            EntityId::new(subject_id),
        );
        let action_uid = EntityUid::from_type_name_and_id(
            EntityTypeName::from_str("Action").expect("valid Action type"),
            EntityId::new(action_name),
        );
        let resource_uid = EntityUid::from_type_name_and_id(
            EntityTypeName::from_str(resource_type_name).expect("valid resource type"),
            EntityId::new(resource_id),
        );

        // The lab only authorizes known users and resources, even with permissive policies.
        let missing = if self.entities.get(&principal_uid).is_none() {
            Some("DENY_UNKNOWN_SUBJECT")
        } else if self.entities.get(&resource_uid).is_none() {
            Some("DENY_UNKNOWN_RESOURCE")
        } else {
            None
        };
        if let Some(reason) = missing {
            return Ok(AuthorizeResponse {
                allow: false,
                decision: "deny".into(),
                reason_code: reason.into(),
                determining_policies: Vec::new(),
                engine_latency_ms: 0.0,
            });
        }

        let cedar_request = Request::new(
            principal_uid.clone(),
            action_uid,
            resource_uid.clone(),
            Context::empty(),
            Some(&self.schema),
        )
        .map_err(|e| ValidationError::InvalidInput(format!("invalid Cedar request: {}", e)))?;

        let started = Instant::now();
        let response =
            self.authorizer
                .is_authorized(&cedar_request, &self.policies, &self.entities);
        let elapsed_ms = started.elapsed().as_secs_f64() * 1000.0;
        // Cedar can skip an errored policy. Treat even an apparent allow as an engine failure.
        if response.diagnostics().errors().next().is_some() {
            return Err(ValidationError::EngineFailure);
        }

        let mut determining_policies: Vec<String> = response
            .diagnostics()
            .reason()
            .map(|pid| {
                self.policies
                    .policy(pid)
                    .and_then(|p| p.annotation("id").map(str::to_string))
                    .unwrap_or_else(|| pid.to_string())
            })
            .collect();
        determining_policies.sort();

        let allow = response.decision() == Decision::Allow;
        let decision = if allow { "allow" } else { "deny" }.to_string();
        let reason_code = if allow {
            map_allow_reason_code(&determining_policies).to_string()
        } else {
            "DENY_POLICY_REJECTED".to_string()
        };

        Ok(AuthorizeResponse {
            allow,
            decision,
            reason_code,
            determining_policies,
            engine_latency_ms: (elapsed_ms * 1000.0).round() / 1000.0,
        })
    }
}

fn map_allow_reason_code(determining_policies: &[String]) -> &'static str {
    for id in determining_policies {
        match id.as_str() {
            "fr01_syllabus_edit" | "fr01_syllabus_view" => return "ALLOW_SYLLABUS_SAME_FACULTY",
            "fr03_course_view_enrolled" => return "ALLOW_COURSE_ENROLLED",
            "fr05_course_view_instructor" | "fr05_course_edit_instructor" => {
                return "ALLOW_COURSE_INSTRUCTOR"
            }
            _ => {}
        }
    }
    "ALLOW_POLICY_GRANTED"
}
