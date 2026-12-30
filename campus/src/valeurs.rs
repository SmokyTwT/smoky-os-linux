//! Valeurs JSON lues comme le faisait l'ancienne appli, et le même JSON écrit. Tout ce qui vient de la Moodle passe par ici : un type
//! inattendu vaut une valeur vide, jamais un arrêt.

use serde::Serialize;
use serde_json::ser::{Formatter, Serializer};
use serde_json::{Map, Value};
use std::io::{self, Write};

pub type Objet = Map<String, Value>;

/// Un texte, sinon vide.
pub fn texte(v: &Value, cle: &str) -> String {
    v.get(cle).and_then(Value::as_str).unwrap_or_default().into()
}

/// Comme str() de Python pour un numéro ou un texte ; vide pour le reste.
pub fn nom(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(t)) => t.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => String::new(),
    }
}

/// Les éléments d'une liste, aucun si ce n'en est pas une.
pub fn liste<'a>(v: &'a Value, cle: &str) -> &'a [Value] {
    v.get(cle).and_then(Value::as_array).map_or(&[], Vec::as_slice)
}

/// « Vrai » au sens de Python
pub fn plein(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64() != Some(0.0),
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(l)) => !l.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

/// Entier, comme int() de Python ; 0 si ce n'en est pas un.
pub fn entier(v: Option<&Value>) -> i64 {
    match v {
        Some(Value::Bool(b)) => i64::from(*b),
        Some(Value::Number(n)) => n.as_i64().or_else(|| n.as_f64().filter(|f| f.abs() < 9e15).map(|f| f as i64)).unwrap_or(0),
        Some(Value::String(s)) => s.trim().parse().unwrap_or(0),
        _ => 0,
    }
}

/// Date Unix reçue de la Moodle ; 0 (« sans date ») si elle est absurde (millisecondes, texte, après 2100).
pub fn date_sure(v: Option<&Value>) -> i64 {
    Some(entier(v)).filter(|d| (1..4_102_444_800).contains(d)).unwrap_or(0)
}

/// « {"a": 1, "b": [2, 3]} » : les séparateurs de json.dumps
struct CommePython;

impl Formatter for CommePython {
    fn begin_array_value<W: ?Sized + Write>(&mut self, w: &mut W, premier: bool) -> io::Result<()> {
        if premier { Ok(()) } else { w.write_all(b", ") }
    }
    fn begin_object_key<W: ?Sized + Write>(&mut self, w: &mut W, premier: bool) -> io::Result<()> {
        if premier { Ok(()) } else { w.write_all(b", ") }
    }
    fn begin_object_value<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        w.write_all(b": ")
    }
}

/// Comme json.dumps(…, ensure_ascii=False)
pub fn json(v: &impl Serialize) -> Vec<u8> {
    let mut t = vec![];
    v.serialize(&mut Serializer::with_formatter(&mut t, CommePython)).expect("un JSON s'écrit toujours en mémoire");
    t
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json as j;

    #[test]
    fn comme_python() {
        assert_eq!(json(&j!({"a": [1, "é\"\n"], "b": {}, "c": {"d": null}})), "{\"a\": [1, \"é\\\"\\n\"], \"b\": {}, \"c\": {\"d\": null}}".as_bytes());
        assert_eq!([j!("12"), j!(12.7), j!(true), j!("x"), j!(null), j!([1])].map(|v| entier(Some(&v))), [12, 12, 1, 0, 0, 0]);
        assert_eq!([j!(1_700_000_000), j!(1_700_000_000_000_i64), j!(-5), j!("bientôt")].map(|v| date_sure(Some(&v))), [1_700_000_000, 0, 0, 0]);
    }
}
