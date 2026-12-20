use std::collections::{BTreeMap, HashMap, HashSet};

use flate2::read::GzDecoder;
use pagefind_web::{SearchIndex, init_pagefind, load_filter_chunk, load_index_chunk};
use serde::Deserialize;
use std::io::Read;
use unicode_categories::UnicodeCategories;
use unicode_normalization::{UnicodeNormalization, char::is_combining_mark};

type LoadChunk = fn(*mut SearchIndex, &[u8]) -> *mut SearchIndex;

const INDEX: &[u8] = include_bytes!("../target/catalog-index.bin");

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Row {
    pub url: String,
    pub name: String,
    pub version: String,
    pub repository: String,
    pub branch: String,
    pub architecture: String,
    pub license: String,
    pub build_time: f64,
}

#[derive(Deserialize)]
struct Bundle {
    metadata: Range,
    indexes: HashMap<String, Range>,
    filters: HashMap<String, Range>,
    rows: HashMap<String, Range>,
}

#[derive(Deserialize)]
struct Match {
    #[serde(rename = "p")]
    hash: String,
    #[serde(rename = "s")]
    score: f64,
}

#[derive(Deserialize)]
struct Response {
    results: Vec<Match>,
}

type Range = (usize, usize);
type Error = Box<dyn std::error::Error>;

pub struct Search {
    index: *mut SearchIndex,
    bundle: Bundle,
    data: &'static [u8],
}

fn chunk(data: &[u8], (start, len): Range) -> Result<Vec<u8>, Error> {
    let bytes = data
        .get(start..start.saturating_add(len))
        .ok_or("Missing Pagefind data")?;
    let mut out = Vec::new();
    GzDecoder::new(bytes).read_to_end(&mut out)?;
    Ok(out)
}

impl Search {
    pub fn new() -> Result<Self, Error> {
        let header = u32::from_le_bytes(INDEX[..4].try_into()?) as usize;
        let bundle: Bundle = serde_json::from_slice(&chunk(INDEX, (4, header))?)?;
        let data = &INDEX[4 + header..];
        let index = init_pagefind(&chunk(data, bundle.metadata)?);
        if index.is_null() {
            return Err("Invalid Pagefind metadata".into());
        }
        Ok(Self {
            index,
            bundle,
            data,
        })
    }

    /// Keep a single display block alive while projecting a result page.
    pub fn page(&self, hashes: &[String]) -> Result<Vec<Row>, Error> {
        let mut blocks: BTreeMap<Range, Vec<(usize, &str)>> = BTreeMap::new();
        for (i, key) in hashes.iter().enumerate() {
            let range = *self.bundle.rows.get(key).ok_or("Missing package row")?;
            blocks.entry(range).or_default().push((i, key));
        }
        let mut page = Vec::with_capacity(hashes.len());
        for (range, keys) in blocks {
            let mut rows: HashMap<String, Row> = serde_json::from_slice(&chunk(self.data, range)?)?;
            for (i, key) in keys {
                page.push((i, rows.remove(key).ok_or("Missing package row")?));
            }
        }
        page.sort_unstable_by_key(|r| r.0);
        Ok(page.into_iter().map(|(_, row)| row).collect())
    }

    pub fn find(
        &mut self,
        term: &str,
        filters: BTreeMap<&str, &str>,
    ) -> Result<Vec<String>, Error> {
        let exact_phrase = term.starts_with('"') && term.ends_with('"') && term.len() > 2;
        let original = term
            .chars()
            .filter(|c| "-+._".contains(*c) || !c.is_punctuation())
            .flat_map(char::to_lowercase)
            .collect::<String>()
            .split_whitespace()
            .collect::<Vec<_>>()
            .join(" ");
        let normalized: String = original.nfd().filter(|c| !is_combining_mark(*c)).collect();
        if !term.is_empty() && normalized.is_empty() {
            return Ok(Vec::new());
        }
        let is_package_name = term.starts_with(|c: char| c.is_ascii_alphanumeric())
            && term
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || "-+._~".contains(c));
        let mut matches = self.run(&normalized, &original, &filters, exact_phrase)?;
        if is_package_name {
            let name = term.to_ascii_lowercase();
            let named_filters = filters
                .into_iter()
                .chain([("packageName", name.as_str())])
                .collect();
            let mut named = self.run("", "", &named_filters, false)?;
            let exact: HashSet<_> = named.iter().map(|row| row.hash.as_str()).collect();
            matches.retain(|row| !exact.contains(row.hash.as_str()));
            named.extend(matches);
            matches = named;
        }
        Ok(matches.into_iter().map(|row| row.hash).collect())
    }

    fn run(
        &mut self,
        query: &str,
        original: &str,
        filters: &BTreeMap<&str, &str>,
        exact: bool,
    ) -> Result<Vec<Match>, Error> {
        if self.index.is_null() {
            return Err("Invalid Pagefind index".into());
        }
        let filters = serde_json::to_string(filters)?;
        let requested: Vec<String> =
            serde_json::from_str(&pagefind_web::request_indexes(self.index, query))?;
        let wanted: Vec<String> =
            serde_json::from_str(&pagefind_web::request_filter_indexes(self.index, &filters))?;
        for (keys, available, load) in [
            (
                requested,
                &mut self.bundle.indexes,
                load_index_chunk as LoadChunk,
            ),
            (
                wanted,
                &mut self.bundle.filters,
                load_filter_chunk as LoadChunk,
            ),
        ] {
            for key in keys {
                if let Some(range) = available.remove(&key) {
                    self.index = load(self.index, &chunk(self.data, range)?);
                    if self.index.is_null() {
                        return Err("Invalid Pagefind chunk".into());
                    }
                }
            }
        }
        let sort = if query.is_empty() { "browse:asc" } else { "" };
        let json = pagefind_web::search(self.index, query, original, &filters, sort, exact, false);
        let mut response: Response = serde_json::from_str(&json)?;
        response.results.sort_by(|a, b| b.score.total_cmp(&a.score));
        Ok(response.results)
    }
}

impl Drop for Search {
    fn drop(&mut self) {
        if !self.index.is_null() {
            // Pagefind transfers ownership of its boxed search index to the caller.
            unsafe { drop(Box::from_raw(self.index)) };
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn lazy_search_preserves_browse_and_ranked_rows() {
        let mut search = Search::new().unwrap();
        let initial = search.bundle.indexes.len();
        let all = search.find("", BTreeMap::new()).unwrap();
        assert_eq!(all.len(), search.bundle.rows.len());
        assert_eq!(initial, search.bundle.indexes.len());
        let page = search.page(&all[..all.len().min(25)]).unwrap();
        let first = &page[0];
        let hits = search
            .find(
                &first.name,
                BTreeMap::from([("architecture", first.architecture.as_str())]),
            )
            .unwrap();
        let found = search.page(&hits[..hits.len().min(25)]).unwrap();
        assert_eq!(found[0].name, first.name);
        assert!(
            found
                .iter()
                .all(|row| row.architecture == first.architecture)
        );
        assert!(search.bundle.indexes.len() < initial);
    }
}
