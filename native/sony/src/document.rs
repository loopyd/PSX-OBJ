use std::num::NonZeroU8;
use std::ops::Range;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct DocumentId(pub u128);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct RecordId {
    pub document: DocumentId,
    pub ordinal: usize,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Precision {
    pub signed: bool,
    pub width: NonZeroU8,
    pub fractional_bits: u8,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Encoding {
    Integer(Precision),
    Float32,
    Opaque,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Overflow { offset: usize },
    Bounds { offset: usize, length: usize },
    Limit { maximum: usize },
    Link(RecordId),
    InvalidPrecision(Precision),
    Invalid { offset: usize, field: &'static str },
}

#[derive(Debug)]
pub struct Record {
    range: Range<usize>,
    pub encoding: Encoding,
}

pub struct Document<'a> {
    id: DocumentId,
    source: &'a [u8],
    records: Vec<Record>,
    limit: usize,
}

impl<'a> Document<'a> {
    pub fn new(id: DocumentId, source: &'a [u8], limit: usize) -> Self {
        Self {
            id,
            source,
            records: Vec::new(),
            limit,
        }
    }

    pub fn record(
        &mut self,
        offset: usize,
        count: usize,
        stride: usize,
        encoding: Encoding,
    ) -> Result<RecordId, Error> {
        if self.records.len() >= self.limit {
            return Err(Error::Limit {
                maximum: self.limit,
            });
        }
        if let Encoding::Integer(p) = encoding
            && (p.width.get() > 64 || p.fractional_bits > p.width.get() - u8::from(p.signed))
        {
            return Err(Error::InvalidPrecision(p));
        }
        let length = count
            .checked_mul(stride)
            .ok_or(Error::Overflow { offset })?;
        let end = offset
            .checked_add(length)
            .ok_or(Error::Overflow { offset })?;
        if (count != 0 && stride == 0) || end > self.source.len() {
            return Err(Error::Bounds { offset, length });
        }
        let id = RecordId {
            document: self.id,
            ordinal: self.records.len(),
        };
        self.records.push(Record {
            range: offset..end,
            encoding,
        });
        Ok(id)
    }

    pub fn resolve(&self, id: RecordId) -> Result<(&Record, &'a [u8]), Error> {
        if id.document != self.id {
            return Err(Error::Link(id));
        }
        let record = self.records.get(id.ordinal).ok_or(Error::Link(id))?;
        Ok((record, &self.source[record.range.clone()]))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn failed_reads_do_not_exhaust_capacity() {
        let mut doc = Document::new(DocumentId(9), b"X\x80\xff", 1);
        assert_eq!(
            doc.record(1, usize::MAX, 2, Encoding::Opaque),
            Err(Error::Overflow { offset: 1 })
        );
        assert_eq!(
            doc.record(usize::MAX, 1, 1, Encoding::Opaque),
            Err(Error::Overflow { offset: usize::MAX })
        );
        assert_eq!(
            doc.record(2, 2, 1, Encoding::Opaque),
            Err(Error::Bounds {
                offset: 2,
                length: 2
            })
        );
        let id = doc.record(1, 2, 1, Encoding::Opaque).unwrap();
        assert_eq!(doc.resolve(id).unwrap().1, b"\x80\xff");
        assert_eq!(
            doc.record(0, 1, 1, Encoding::Opaque),
            Err(Error::Limit { maximum: 1 })
        );
        for bad in [
            RecordId {
                document: DocumentId(10),
                ..id
            },
            RecordId { ordinal: 1, ..id },
        ] {
            assert!(matches!(doc.resolve(bad),Err(Error::Link(key)) if key==bad));
        }
    }

    #[test]
    fn sign_reserves_one_bit() {
        let mut doc = Document::new(DocumentId(3), &[0, 16], 1);
        let mut p = Precision {
            signed: true,
            width: NonZeroU8::new(16).unwrap(),
            fractional_bits: 16,
        };
        assert_eq!(
            doc.record(0, 1, 2, Encoding::Integer(p)),
            Err(Error::InvalidPrecision(p))
        );
        p.fractional_bits = 12;
        let id = doc.record(0, 1, 2, Encoding::Integer(p)).unwrap();
        assert_eq!(doc.resolve(id).unwrap().0.encoding, Encoding::Integer(p));
    }
}
