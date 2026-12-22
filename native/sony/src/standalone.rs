use crate::{document::Error, pmd, rsd, tmd};
use std::fmt::Write;

pub struct Set {
    pub pmd: Vec<u8>,
    pub companions: rsd::Files,
}

fn unsupported() -> Error {
    Error::Invalid {
        offset: 0,
        field: "single flat F3 source required",
    }
}

pub fn compile(source: &[u8]) -> Result<Set, Error> {
    let objects = tmd::decode(source)?;
    let [obj] = objects.as_slice() else {
        return Err(unsupported());
    };
    let n = obj.primitives.len();
    if obj.scale != 0
        || n == 0
        || n > 65535
        || obj.vertices.len() > 65536
        || obj.normals.len() > 65536
    {
        return Err(unsupported());
    }
    let pool = 28 + n * 52;
    let mut pmd = Vec::with_capacity(pool + obj.vertices.len() * 8);
    pmd.extend(
        [66, 24, pool as u32, 1, 1, 24, 0xc0000 | n as u32]
            .into_iter()
            .flat_map(u32::to_le_bytes),
    );
    let mut ply = format!(
        "@PLY940102\n{} {} {n}\n",
        obj.vertices.len(),
        obj.normals.len()
    );
    let mut mat = format!("@MAT940801\n{n}\n");
    for v in obj.vertices.iter().chain(obj.normals) {
        let [x, y, z] = tmd::vector(v);
        writeln!(ply, "{x} {y} {z}").unwrap();
    }
    for (index, p) in obj.primitives.iter().enumerate() {
        let tmd::Body::Polygon {
            vertices,
            normals,
            colors,
            ..
        } = &p.body
        else {
            return Err(unsupported());
        };
        if p.mode != 32 || p.flags != 0 {
            return Err(unsupported());
        }
        let [a, b, c] = vertices[..] else {
            return Err(unsupported());
        };
        let norm = normals[0];
        let [r, g, b0, _] = colors[0];
        writeln!(ply, "0 {a} {b} {c} 0 {norm} {norm} {norm} 0").unwrap();
        writeln!(mat, "{index} 0 F C {r} {g} {b0}").unwrap();
        for _ in 0..2 {
            pmd.extend([0, 0, 0, 4, r, g, b0, 32]);
            pmd.extend([0; 12]);
        }
        for &id in vertices {
            pmd.extend((8 * u32::from(id)).to_le_bytes());
        }
    }
    pmd.extend(obj.vertices.as_flattened());
    let companions = rsd::Files::from([
        (
            "model.rsd".into(),
            b"@RSD940102\nPLY=model.ply\nMAT=model.mat\nNTEX=0\n".to_vec(),
        ),
        ("model.ply".into(), ply.into_bytes()),
        ("model.mat".into(), mat.into_bytes()),
    ]);
    rsd::Set::open(&companions, "model.rsd").map_err(|_| unsupported())?;
    pmd::decode(&pmd)?;
    Ok(Set { pmd, companions })
}
