use super::{Call, Client, Kind, Reply, Result, View, DEADLINE, MEDIA};
use latent_rpc::{control::v1 as c, invocation::v1 as i, phase4, transaction::v1 as t};
use t::transaction_service_client::TransactionServiceClient;

pub(super) fn namespace() -> t::NamespaceSelector {
    t::NamespaceSelector {
        tenant: "examples".into(),
        namespace: "transactional-aggregate".into(),
        incarnation: "1".into(),
    }
}

impl Call {
    fn selector(self) -> t::CommandSelector {
        t::CommandSelector {
            namespace: Some(namespace()),
            operation: "update".into(),
            entity: None,
            client_key: self.key(),
            shared_recovery_scope: None,
        }
    }

    fn invocation(self) -> i::InvokeRequest {
        let write = matches!(self.kind, Kind::Update | Kind::Stale);
        let function = if write { "update" } else { "query" };
        let entity = self.entity;
        let payload = if write {
            format!("[{entity},1,false]")
        } else {
            format!("[{entity}]")
        };
        i::InvokeRequest {
            target: Some(i::InvocationTarget {
                tenant: "examples".into(),
                service: "examples/native-counter".into(),
                contract: "examples:native-counter/api@1.0.0".into(),
                function: function.into(),
                route: Some("native-counter".into()),
            }),
            media_type: MEDIA.into(),
            payload: payload.into_bytes(),
            budget: Some(i::ResourceBudget {
                cpu_fuel: 100_000_000,
                memory_bytes: 67_108_864,
                state_read_bytes: 4_194_304,
                state_write_bytes: if write { 2_097_152 } else { 0 },
                wall_time_limit_millis: Some(20_000),
                ..Default::default()
            }),
            ..Default::default()
        }
    }
}

impl Client {
    fn authorized<T>(&self, body: T) -> tonic::Request<T> {
        let mut req = tonic::Request::new(body);
        req.metadata_mut()
            .insert("authorization", self.token.clone());
        req.set_timeout(DEADLINE);
        req
    }

    pub(super) async fn execute(&self, call: Call, view: Option<View>) -> Result<Reply> {
        self.validate(self.exchange(call, view, None).await?)
    }

    pub(super) async fn exchange(
        &self,
        call: Call,
        view: Option<View>,
        retry_attempt: Option<t::RetryAttempt>,
    ) -> Result<phase4::Response> {
        let mut client = TransactionServiceClient::new(self.channel.clone())
            .max_decoding_message_size(phase4::MAX_RESPONSE_BYTES)
            .max_encoding_message_size(phase4::MAX_REQUEST_BYTES);
        let profile = Some(phase4::current_profile());
        let request: phase4::Request = match call.kind {
            Kind::Update | Kind::Stale => t::InvokeCommandRequest {
                profile,
                invocation: Some(call.invocation()),
                command: Some(call.selector()),
                input_format: "lsf-wit-values-v1".into(),
                expected_versions: if call.kind == Kind::Stale {
                    vec![t::ExpectedVersion {
                        key: b"aggregate/count/\0".to_vec(),
                        expectation: Some(t::expected_version::Expectation::Absent(true)),
                    }]
                } else {
                    Vec::new()
                },
                retry_attempt,
            }
            .into(),
            Kind::Query => t::QueryRequest {
                profile,
                invocation: Some(call.invocation()),
                namespace: Some(namespace()),
                entity: None,
                minimum_view_version: view.map(|v| v.token),
            }
            .into(),
            Kind::Lookup => t::LookupCommandRequest {
                profile,
                command: Some(call.selector()),
                attempt_id: None,
                authorization_publication: Some(c::PublicationRef {
                    id: self.publication.clone(),
                    tenant: "examples".into(),
                }),
            }
            .into(),
        };
        request.validate().map_err(|_| "invalid-request")?;
        let expected = request.association();
        let reply: phase4::Response = match request {
            phase4::Request::InvokeCommand(v) => client
                .invoke_command(self.authorized(*v))
                .await
                .map_err(|error| status(&error))?
                .into_inner()
                .into(),
            phase4::Request::Query(v) => client
                .query(self.authorized(*v))
                .await
                .map_err(|error| status(&error))?
                .into_inner()
                .into(),
            phase4::Request::LookupCommand(v) => client
                .lookup_command(self.authorized(*v))
                .await
                .map_err(|error| status(&error))?
                .into_inner()
                .into(),
            _ => return Err("unexpected-request"),
        };
        reply
            .validate_association(&expected)
            .map_err(|_| "invalid-association")?;
        Ok(reply)
    }
}

fn status(s: &tonic::Status) -> &'static str {
    match s.code() {
        tonic::Code::ResourceExhausted => "capacity",
        tonic::Code::Aborted => "conflict",
        tonic::Code::Cancelled => "cancelled",
        tonic::Code::DeadlineExceeded => "timeout",
        tonic::Code::PermissionDenied => "denied",
        tonic::Code::InvalidArgument => "invalid",
        tonic::Code::NotFound => "absent",
        tonic::Code::FailedPrecondition => "precondition",
        tonic::Code::Unavailable => "unavailable",
        _ => "rpc-failed",
    }
}
