//! Socket-only timeouts bound a real socket observation.
#[derive(Clone)]
pub struct Timer(u64);

impl Timer {
    pub fn new(deadline: u64) -> Self {
        Self(deadline)
    }

    pub fn deadline(&self) -> u64 {
        self.0
    }

    pub fn ready(&self, now: u64) -> bool {
        self.0 <= now
    }

    pub fn wait_only(&self) {
        panic!("timer-only wait requires an activation timer grant");
    }

    pub fn enter_poll() {}
}
