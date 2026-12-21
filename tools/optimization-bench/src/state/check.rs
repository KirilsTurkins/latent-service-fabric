use super::{request::namespace, Client, Reply, Result, MEDIA};
use latent_rpc::{invocation::v1 as i, phase4, transaction::v1 as t};
use prost::Message;
use sha2::{Digest, Sha256};

fn value(success: &i::Success) -> Result<u64> {
    if !success.effect_ids.is_empty() || success.media_type != MEDIA || success.payload.len() > 48 {
        return Err("result-shape");
    }
    let payload: serde_json::Value =
        serde_json::from_slice(&success.payload).map_err(|_| "json")?;
    let text = payload[0]["ok"].as_str().ok_or("unsigned-value")?;
    let count = text.parse::<u64>().map_err(|_| "integer")?;
    if success.payload != format!(r#"[{{"ok":"{count}"}}]"#).as_bytes() {
        return Err("noncanonical-value");
    }
    Ok(count)
}

fn success(invocation: Option<&i::InvokeResponse>) -> Result<&i::Success> {
    match invocation.and_then(|item| item.result.as_ref()) {
        Some(i::invoke_response::Result::Success(ok)) => Ok(ok),
        Some(i::invoke_response::Result::DeclaredError(_)) => Err("declared"),
        Some(i::invoke_response::Result::PlatformFailure(error)) => {
            Err(match error.code.as_str() {
                "state-conflict" => "conflict",
                "deadline-exceeded" => "timeout",
                "resource-exhausted" | "admission-rejected" => "capacity",
                "cancelled" => "cancelled",
                "unavailable" => "unavailable",
                "permission-denied" => "denied",
                _ => "platform",
            })
        }
        None => Err("lost"),
    }
}

impl Client {
    pub(super) fn source(&self, source: Option<&t::SourceIdentity>) -> Result<()> {
        let source = source.ok_or("source")?;
        if source.publication_id != self.publication || source.component_digest != self.component {
            return Err("wrong-source");
        }
        Ok(())
    }

    fn committed(
        &self,
        command: Option<t::CommandInspection>,
        replayed: bool,
        delivered: Option<&i::Success>,
    ) -> Result<Reply> {
        let c = command.ok_or("missing-command")?;
        self.source(c.source.as_ref())?;
        if !c.metadata_durable
            || !c.application_state_committed
            || c.outcome() != t::CommandOutcome::Committed
            || c.cleanup_failure.is_some()
        {
            return Err(match c.outcome() {
                t::CommandOutcome::Rejected => "rejection",
                t::CommandOutcome::Aborted => "aborted",
                _ => "uncertain",
            });
        }
        let result = match c.retained_result.as_ref() {
            Some(t::command_inspection::RetainedResult::Success(result)) => result,
            None => delivered.ok_or("missing-result")?,
            _ => return Err("wrong-disposition"),
        };
        let commit = c.commit.ok_or("missing-commit")?;
        if !commit.effect_ids.is_empty()
            || c.command_id != commit.command_id
            || c.attempt_id != commit.attempt_id
        {
            return Err("wrong-commit");
        }
        let mut digest = Sha256::new();
        digest.update(commit.encode_to_vec());
        digest.update(c.fingerprint_sha256);
        digest.update(&result.payload);
        let token = commit.committed_version;
        Ok(Reply {
            value: value(result)?,
            version: phase4::namespace_view_generation(&token, &namespace())
                .map_err(|_| "commit-version")?,
            identity: Some(format!(
                "sha256:{:x}",
                latent_core::digest::HexDigest(digest.finalize())
            )),
            replayed,
            token,
        })
    }

    pub(super) fn validate(&self, response: phase4::Response) -> Result<Reply> {
        match response {
            phase4::Response::InvokeCommand(response) => {
                let sent = success(response.invocation.as_ref())?;
                let returned = value(sent)?;
                let record = self.committed(response.command, response.replayed, Some(sent))?;
                if returned != record.value {
                    return Err("different-result");
                }
                Ok(record)
            }
            phase4::Response::LookupCommand(response) => {
                self.committed(response.command, false, None)
            }
            phase4::Response::Query(response) => {
                self.source(response.source.as_ref())?;
                let result = success(response.invocation.as_ref())?;
                if result.committed_state_version.is_some() {
                    return Err("query-mutated");
                }
                let token = response.view.ok_or("missing-view")?.version;
                Ok(Reply {
                    value: value(result)?,
                    version: phase4::namespace_view_generation(&token, &namespace())
                        .map_err(|_| "query-version")?,
                    identity: None,
                    replayed: false,
                    token,
                })
            }
            _ => Err("unexpected-response"),
        }
    }
}
