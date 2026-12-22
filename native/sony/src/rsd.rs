use std::{
    collections::{BTreeMap, BTreeSet},
    ops::{Range, RangeInclusive},
};

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Invalid(&'static str),
    Companion(String),
    Token(usize),
}

type Result<T> = std::result::Result<T, Error>;
type Rows<'a> = Vec<Vec<&'a str>>;
pub type Files = BTreeMap<String, Vec<u8>>;

#[derive(Debug)]
struct Text<'a> {
    rows: Rows<'a>,
    spans: Vec<Range<usize>>,
}

fn parse<'a>(bytes: &'a [u8], kind: &str) -> Result<Text<'a>> {
    if !bytes.is_ascii() || bytes.contains(&0) || bytes.len() > 32 * 1024 * 1024 {
        return Err(Error::Invalid("ASCII source"));
    }
    let raw = std::str::from_utf8(bytes).map_err(|_| Error::Invalid("ASCII"))?;
    let mut spans = Vec::new();
    let mut rows = Vec::new();
    for line in raw.lines() {
        let mut row = Vec::new();
        for token in line
            .split('#')
            .next()
            .unwrap_or_default()
            .split(|c: char| c.is_ascii_whitespace() || c == '=')
            .filter(|s| !s.is_empty())
        {
            if spans.len() >= 1_000_000 {
                return Err(Error::Invalid("token limit"));
            }
            let start = token.as_ptr() as usize - raw.as_ptr() as usize;
            spans.push(start..start + token.len());
            row.push(token);
        }
        if !row.is_empty() {
            rows.push(row)
        }
    }
    let header = rows
        .first()
        .filter(|r| r.len() == 1)
        .ok_or(Error::Invalid("header"))?[0];
    if !header
        .strip_prefix(&format!("@{kind}"))
        .is_some_and(|v| v.len() == 6 && v.bytes().all(|b| b.is_ascii_digit()))
    {
        return Err(Error::Invalid("signature"));
    }
    rows.remove(0);
    Ok(Text { rows, spans })
}

fn number(s: &str) -> Result<usize> {
    s.parse().map_err(|_| Error::Invalid("index"))
}
fn scalar(row: &[&str]) -> Result<usize> {
    let [value] = row else {
        return Err(Error::Invalid("scalar"));
    };
    number(value)
}
fn indices(token: &str, limit: usize) -> Result<RangeInclusive<usize>> {
    let (a, b) = token.split_once('-').unwrap_or((token, token));
    let (a, b) = (number(a)?, number(b)?);
    if a > b || b >= limit {
        return Err(Error::Invalid("index range"));
    }
    Ok(a..=b)
}

fn companion<'a>(files: &'a Files, name: &str) -> Result<&'a [u8]> {
    if name.is_empty() || matches!(name, "." | "..") || name.contains(['/', '\\', ':']) {
        return Err(Error::Companion(name.into()));
    }
    files
        .get(name)
        .map(Vec::as_slice)
        .ok_or_else(|| Error::Companion(name.into()))
}

#[derive(Debug)]
pub struct Set<'a> {
    pub references: BTreeMap<&'a str, &'a str>,
    pub polygons: Rows<'a>,
    pub materials: BTreeMap<usize, std::rc::Rc<[&'a str]>>,
    pub groups: BTreeMap<&'a str, Vec<usize>>,
    pub coordinates: Vec<Coordinate>,
    documents: BTreeMap<&'a str, Text<'a>>,
    files: &'a Files,
    root: &'a str,
}

#[derive(Debug)]
pub struct Coordinate {
    pub transform: [i32; 15],
    pub parent: usize,
    pub vertices: Vec<usize>,
}

impl<'a> Set<'a> {
    pub fn open(files: &'a Files, root: &'a str) -> Result<Self> {
        let source = parse(companion(files, root)?, "RSD")?;
        let mut references = BTreeMap::new();
        let mut documents = BTreeMap::new();
        let mut textures = 0;
        for row in &source.rows {
            let &[key, value] = row.as_slice() else {
                return Err(Error::Invalid("assignment"));
            };
            if key == "NTEX" {
                textures = number(value)?;
                continue;
            }
            if references.insert(key, value).is_some() {
                return Err(Error::Invalid("duplicate assignment"));
            }
            let bytes = companion(files, value)?;
            if key.starts_with("TEX[") {
                if !bytes.starts_with(&16u32.to_le_bytes()) {
                    return Err(Error::Companion(value.into()));
                }
            } else {
                if !matches!(key, "MAT" | "PLY" | "GRP" | "COD") {
                    return Err(Error::Invalid("unsupported companion"));
                }
                documents.insert(key, parse(bytes, key)?);
            }
        }
        if textures != references.keys().filter(|k| k.starts_with("TEX[")).count()
            || (0..textures).any(|i| !references.contains_key(format!("TEX[{i}]").as_str()))
        {
            return Err(Error::Invalid("texture table"));
        }
        documents.insert("RSD", source);
        let ply = &documents
            .get("PLY")
            .ok_or(Error::Companion("PLY".into()))?
            .rows;
        let [sizes, body @ ..] = ply.as_slice() else {
            return Err(Error::Invalid("PLY"));
        };
        let &[v, n, p] = sizes.as_slice() else {
            return Err(Error::Invalid("PLY counts"));
        };
        let (v, n, p) = (number(v)?, number(n)?, number(p)?);
        if v.checked_add(n).and_then(|s| s.checked_add(p)) != Some(body.len()) {
            return Err(Error::Invalid("PLY count"));
        }
        for row in &body[..v + n] {
            if row.len() != 3
                || row
                    .iter()
                    .any(|s| !s.parse::<f64>().is_ok_and(f64::is_finite))
            {
                return Err(Error::Invalid("vector"));
            }
        }
        let polygons = body[v + n..].to_vec();
        for row in &polygons {
            if row.len() != 9 || !matches!(row[0], "0" | "1") {
                return Err(Error::Invalid("polygon"));
            }
            for i in 1..=3 + number(row[0])? {
                if number(row[i])? >= v || number(row[4 + i])? >= n {
                    return Err(Error::Invalid("polygon reference"));
                }
            }
        }
        let mat = &documents
            .get("MAT")
            .ok_or(Error::Companion("MAT".into()))?
            .rows;
        let [size, rows @ ..] = mat.as_slice() else {
            return Err(Error::Invalid("MAT"));
        };
        if scalar(size)? != rows.len() {
            return Err(Error::Invalid("MAT count"));
        }
        let mut materials = BTreeMap::new();
        for row in rows {
            if row.len() < 5 {
                return Err(Error::Invalid("material"));
            }
            if row[3].starts_with('T') && number(row[4])? >= textures {
                return Err(Error::Invalid("texture index"));
            }
            let material = std::rc::Rc::<[&str]>::from(&row[1..]);
            for index in indices(row[0], p)? {
                if materials.insert(index, material.clone()).is_some() {
                    return Err(Error::Invalid("duplicate material"));
                }
            }
        }
        if materials.len() != p {
            return Err(Error::Invalid("missing material"));
        }
        let groups = documents
            .get("GRP")
            .map(|doc| groups(&doc.rows, p))
            .transpose()?
            .unwrap_or_default();
        let coordinates = documents
            .get("COD")
            .map(|doc| coordinates(&doc.rows, v))
            .transpose()?
            .unwrap_or_default();
        Ok(Self {
            references,
            polygons,
            materials,
            groups,
            coordinates,
            documents,
            files,
            root,
        })
    }

    pub fn positions(&self) -> Result<Vec<[f64; 3]>> {
        let rows = &self.documents["PLY"].rows;
        let count = number(rows[0][0])?;
        rows[1..1 + count]
            .iter()
            .map(|row| {
                let component = |i: usize| row[i].parse().map_err(|_| Error::Invalid("position"));
                Ok([component(0)?, component(1)?, component(2)?])
            })
            .collect()
    }

    pub fn edit(&self, kind: &str, edits: &BTreeMap<usize, String>) -> Result<Files> {
        let doc = self.documents.get(kind).ok_or(Error::Invalid("document"))?;
        let name = if kind == "RSD" {
            self.root
        } else {
            self.references[kind]
        };
        let input = companion(self.files, name)?;
        let mut output = Vec::new();
        let mut cursor = 0;
        for (&id, value) in edits {
            let span = doc.spans.get(id).ok_or(Error::Token(id))?;
            if value.is_empty()
                || !value
                    .bytes()
                    .all(|b| b.is_ascii_graphic() && b != b'#' && b != b'=')
            {
                return Err(Error::Token(id));
            }
            output.extend_from_slice(&input[cursor..span.start]);
            output.extend_from_slice(value.as_bytes());
            cursor = span.end;
        }
        output.extend_from_slice(&input[cursor..]);
        let mut files = self.files.clone();
        files.insert(name.into(), output);
        Set::open(&files, self.root)?;
        Ok(files)
    }
}

fn groups<'a>(rows: &[Vec<&'a str>], limit: usize) -> Result<BTreeMap<&'a str, Vec<usize>>> {
    let mut rows = rows.iter();
    let mut groups = BTreeMap::new();
    let mut budget = 1_000_000usize;
    for _ in 0..scalar(rows.next().ok_or(Error::Invalid("group count"))?)? {
        let &[name, lines, count] = rows.next().ok_or(Error::Invalid("group"))?.as_slice() else {
            return Err(Error::Invalid("group descriptor"));
        };
        let mut members = Vec::new();
        for _ in 0..number(lines)? {
            for token in rows.next().ok_or(Error::Invalid("group members"))? {
                let range = indices(token, limit)?;
                budget = budget
                    .checked_sub(range.end() - range.start() + 1)
                    .ok_or(Error::Invalid("group budget"))?;
                members.extend(range);
            }
        }
        if members.len() != number(count)? || groups.insert(name, members).is_some() {
            return Err(Error::Invalid("group members"));
        }
    }
    if rows.next().is_some() {
        return Err(Error::Invalid("extra group rows"));
    }
    Ok(groups)
}

fn coordinates(rows: &[Vec<&str>], vertices: usize) -> Result<Vec<Coordinate>> {
    let [ogp, count, rest @ ..] = rows else {
        return Err(Error::Invalid("COD"));
    };
    if ogp != &["OGP", "NULL"] {
        return Err(Error::Invalid("external object groups unsupported"));
    }
    let n = scalar(count)?;
    let mut tokens = rest.iter().flatten().copied();
    let mut next = || tokens.next().ok_or(Error::Invalid("coordinate"));
    let mut coords = Vec::new();
    for _ in 0..n {
        let mut transform = [0; 15];
        for value in &mut transform {
            *value = next()?.parse().map_err(|_| Error::Invalid("transform"))?;
        }
        let parent = number(next()?)?;
        if parent >= n {
            return Err(Error::Invalid("coordinate parent"));
        }
        coords.push(Coordinate {
            transform,
            parent,
            vertices: Vec::new(),
        });
    }
    let mut done = BTreeSet::new();
    for (mut i, _) in coords.iter().enumerate() {
        let mut path = BTreeSet::new();
        while !done.contains(&i) && coords[i].parent != i {
            if !path.insert(i) {
                return Err(Error::Invalid("coordinate cycle"));
            }
            i = coords[i].parent;
        }
        done.extend(path);
    }
    let mut assigned = BTreeSet::new();
    while let Some(id) = tokens.next() {
        let coord = coords
            .get_mut(number(id)?)
            .ok_or(Error::Invalid("coordinate index"))?;
        let count = number(tokens.next().ok_or(Error::Invalid("vertex count"))?)?;
        let mut remaining = count;
        while remaining > 0 {
            for vertex in indices(tokens.next().ok_or(Error::Invalid("vertex"))?, vertices)? {
                if remaining == 0 || !assigned.insert(vertex) {
                    return Err(Error::Invalid("vertex membership"));
                }
                coord.vertices.push(vertex);
                remaining -= 1;
            }
        }
    }
    Ok(coords)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn scene() -> Files {
        [
            ("a.rsd","@RSD970401\nPLY=a.ply\nMAT=a.mat\nGRP=a.grp\nCOD=a.cod\nNTEX=1\nTEX[0]=a.tim"),
            ("a.ply","@PLY970401\r\n3 1 1\r\n  0\t0  0 # first\r\n1 0 0\n0 1 0\n0 0 1\n0 0 1 2 0 0 0 0 0"),
            ("a.mat","@MAT970401\n1\n0 0 F T 0 0 0 1 0 0 1 0 0"),
            ("a.grp","@GRP970401\n1\nface 1 1\n0"),
            ("a.cod","@COD970401\nOGP=NULL\n1\n4096 0 0\n0 4096 0\n0 0 4096\n0 0 0\n0 0 0\n0\n0 3 0-2"),
            ("a.tim","\x10\0\0\0\x02\0\0\0\x0e\0\0\0\0\0\0\0\x01\0\x01\0\0\0")
        ].into_iter().map(|(k,v)|(k.into(),v.as_bytes().to_vec())).collect()
    }
    #[test]
    fn patch_one_token_and_reopen() {
        let files = scene();
        let set = Set::open(&files, "a.rsd").unwrap();
        assert_eq!(set.edit("PLY", &BTreeMap::new()).unwrap(), files);
        let edited = set.edit("PLY", &[(4, "-12".into())].into()).unwrap();
        let mut expected = files.clone();
        let ply = String::from_utf8(expected["a.ply"].clone()).unwrap();
        expected.insert("a.ply".into(), ply.replace("  0\t", "  -12\t").into_bytes());
        assert_eq!(edited, expected);
        let reopened = Set::open(&edited, "a.rsd").unwrap();
        assert_eq!(reopened.references, set.references);
        assert_eq!(reopened.groups["face"], [0]);
        assert_eq!(reopened.coordinates[0].vertices, [0, 1, 2]);
        assert_eq!(reopened.materials[&0][3], "0");
    }
    #[test]
    fn reject_broken_associations() {
        let mut files = scene();
        let set = Set::open(&files, "a.rsd").unwrap();
        for (kind, index, value) in [
            ("RSD", 2, "../a.ply"),
            ("MAT", 6, "1"),
            ("GRP", 5, "1"),
            ("PLY", 4, "2 #"),
        ] {
            assert!(set.edit(kind, &[(index, value.into())].into()).is_err())
        }
        files.remove("a.tim");
        assert!(matches!(
            Set::open(&files, "a.rsd"),
            Err(Error::Companion(_))
        ));
    }
}
