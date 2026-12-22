pub mod document;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Container {
    Tmd,
    Pmd,
    HmdOrTod,
}

pub fn signature(bytes: &[u8]) -> Option<Container> {
    match bytes {
        [0x41, 0, 0, 0, ..] => Some(Container::Tmd),
        [0x42, 0, 0, 0, ..] => Some(Container::Pmd),
        [0x50, 0, _, _, ..] => Some(Container::HmdOrTod),
        _ => None,
    }
}

#[test]
fn header_is_only_a_hint() {
    assert_eq!(signature(&[80, 0, 0, 0]), Some(Container::HmdOrTod));
    assert_eq!(signature(&[80]), None);
}
pub mod hmd;
pub mod pmd;
pub mod rsd;
pub mod standalone;
pub mod table;
pub mod tim;
pub mod tmd;
pub mod tod;
