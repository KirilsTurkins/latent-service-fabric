#[cfg(target_arch = "wasm32")]
mod component {
    use core::sync::atomic::{AtomicU32, Ordering};

    wit_bindgen::generate!({ path: "wit", world: "service", generate_all });

    struct Capsule;
    static ENTERED: AtomicU32 = AtomicU32::new(0);
    std::thread_local! {
        static PROGRESS: core::cell::Cell<u32> = const { core::cell::Cell::new(0) };
    }

    impl exports::examples::greeting::api::Guest for Capsule {
        async fn greet(name: String) -> Result<String, String> {
            if ENTERED.fetch_add(1, Ordering::Relaxed) != 0 {
                return Err("retained activation state".into());
            }
            if PROGRESS.replace(1) != 0 {
                return Err("retained thread-local state".into());
            }
            let mut letters: Vec<char> = name.trim().chars().collect();
            wit_bindgen::yield_async().await;
            if name == "wait" {
                loop {
                    wit_bindgen::yield_async().await;
                }
            }
            if letters.is_empty() {
                return Err("Please enter a name.".into());
            }
            letters.reverse();
            wit_bindgen::yield_async().await;
            if PROGRESS.get() != 1 {
                return Err("lost thread-local state across suspension".into());
            }
            Ok(letters.into_iter().collect())
        }
    }

    export!(Capsule);
}
