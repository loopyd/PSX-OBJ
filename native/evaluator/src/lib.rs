pub mod gte;
use std::num::NonZeroU32;

#[derive(Debug, Clone, Copy)]
pub struct Clock {
    pub seconds_numerator: NonZeroU32,
    pub seconds_denominator: NonZeroU32,
}

impl Clock {
    pub fn tick_at(self, frame: u32, fps: NonZeroU32) -> u64 {
        let numerator = u64::from(frame) * u64::from(self.seconds_denominator.get());
        let denominator = u64::from(fps.get()) * u64::from(self.seconds_numerator.get());
        numerator / denominator
    }
}

#[test]
fn samples_hold_until_boundary() {
    let clock = Clock {
        seconds_numerator: NonZeroU32::MIN,
        seconds_denominator: NonZeroU32::new(30).unwrap(),
    };
    let fps = NonZeroU32::new(60).unwrap();
    assert_eq!(clock.tick_at(1, fps), 0);
    assert_eq!(clock.tick_at(2, fps), 1);
}
