//! Independent application counters within a single signed state namespace.
wit_bindgen::generate!({
    path: "wit", world: "service",
    with: {
        "latent:state/key-value@0.2.0": latent_guest::bindings::state,
    },
});

use exports::examples::native_counter::api::{BusinessError, Guest};
use latent_guest::state::{Command, Query, Value, VersionedValue};

const MEDIA: &str = "application/vnd.lsf.aggregate-v1";

fn key(entity: u8) -> Result<Vec<u8>, BusinessError> {
    if entity >= 16 {
        return Err(BusinessError::UnknownEntity);
    }
    let mut key = b"aggregate/count/".to_vec();
    key.push(entity);
    Ok(key)
}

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
    async fn update(entity: u8, delta: u32, reject: bool) -> Result<u64, BusinessError> {
        let key = key(entity)?;
        let mut command = Command::acquire().expect("authorized command");
        let previous = count(command.get(key.clone()).await.expect("read counter"))?;
        let next = previous
            .checked_add(u64::from(delta))
            .ok_or(BusinessError::Overflow)?;
        command
            .put(
                key,
                Value {
                    bytes: next.to_le_bytes().to_vec(),
                    media_type: MEDIA.into(),
                    metadata: vec![],
                },
            )
            .await
            .expect("stage counter");
        if reject {
            return Err(BusinessError::Rejected);
        }
        Ok(next)
    }

    async fn query(entity: u8) -> Result<u64, BusinessError> {
        let mut view = Query::acquire().expect("authorized query");
        count(view.get(key(entity)?).await.expect("read counter"))
    }
}

export!(Counter);
