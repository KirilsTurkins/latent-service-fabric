//! Minimal installed counter. The host owns the transaction and its outcome.
wit_bindgen::generate!({
    path: "wit", world: "service",
    with: {
        "latent:state/key-value@0.2.0": latent_guest::bindings::state,
    },
});

use exports::examples::native_counter::api::{BusinessError, Guest};
use latent_guest::state::{Command, Query, Value, VersionedValue};

const KEY: &[u8] = b"aggregate/count";
const MEDIA: &str = "application/vnd.lsf.aggregate-v1";

fn count(value: Option<VersionedValue>) -> Result<u64, BusinessError> {
    let Some(stored) = value else { return Ok(0) };
    if stored.value.media_type != MEDIA || !stored.value.metadata.is_empty() {
        return Err(BusinessError::MalformedState);
    }
    let bytes = stored
        .value
        .bytes
        .try_into()
        .map_err(|_| BusinessError::MalformedState)?;
    Ok(u64::from_le_bytes(bytes))
}

struct Counter;

impl Guest for Counter {
    async fn update(delta: u32, reject: bool) -> Result<u64, BusinessError> {
        let mut command = Command::acquire().expect("authorized command");
        let previous = count(command.get(KEY.to_vec()).await.expect("read counter"))?;
        let next = previous
            .checked_add(u64::from(delta))
            .ok_or(BusinessError::Overflow)?;
        let value = Value {
            bytes: next.to_le_bytes().to_vec(),
            media_type: MEDIA.into(),
            metadata: vec![],
        };
        command
            .put(KEY.to_vec(), value)
            .await
            .expect("stage counter");
        // Force a rejection after staging to exercise host rollback on a real key.
        if reject {
            return Err(BusinessError::Rejected);
        }
        Ok(next)
    }

    async fn query() -> Result<u64, BusinessError> {
        let mut view = Query::acquire().expect("authorized query");
        count(view.get(KEY.to_vec()).await.expect("read counter"))
    }
}

export!(Counter);
