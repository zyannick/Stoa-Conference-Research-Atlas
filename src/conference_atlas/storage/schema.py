"""Versioned SQLite + FTS5 schema definition for Conference Atlas."""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = "5"

SCHEMA_SQL = """
CREATE TABLE papers (
    id TEXT PRIMARY KEY,
    conference TEXT NOT NULL,
    year INTEGER NOT NULL,
    title TEXT NOT NULL,
    authors TEXT NOT NULL,
    abstract TEXT NOT NULL,
    summary TEXT NOT NULL,
    category TEXT NOT NULL,
    source_topic TEXT NOT NULL,
    url TEXT NOT NULL,
    openreview_url TEXT NOT NULL,
    keywords TEXT NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    cluster_id INTEGER NOT NULL DEFAULT -1,
    extra_json TEXT NOT NULL
);

CREATE VIRTUAL TABLE paper_search USING fts5(
    id UNINDEXED,
    title,
    authors,
    abstract,
    summary,
    topic,
    category,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE clusters (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    keywords TEXT NOT NULL,
    category TEXT NOT NULL,
    paper_count INTEGER NOT NULL,
    venue_counts_json TEXT NOT NULL,
    convergence REAL NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL
);

CREATE TABLE cluster_links (
    source_cluster_id INTEGER NOT NULL,
    target_cluster_id INTEGER NOT NULL,
    similarity REAL NOT NULL,
    rank INTEGER NOT NULL,
    PRIMARY KEY (source_cluster_id, rank)
);

CREATE TABLE paper_neighbors (
    paper_id TEXT NOT NULL,
    neighbor_id TEXT NOT NULL,
    similarity REAL NOT NULL,
    rank INTEGER NOT NULL,
    PRIMARY KEY (paper_id, rank)
);

CREATE TABLE questions (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    label TEXT NOT NULL,
    category TEXT NOT NULL,
    group_name TEXT NOT NULL,
    paper_count INTEGER NOT NULL,
    status TEXT NOT NULL,
    bottom_line TEXT NOT NULL,
    approaches_json TEXT NOT NULL,
    answer_json TEXT NOT NULL,
    paper_ids_json TEXT NOT NULL
);

CREATE VIRTUAL TABLE question_search USING fts5(
    id UNINDEXED,
    question,
    label,
    category,
    group_name,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE question_papers (
    question_id TEXT NOT NULL,
    paper_id TEXT NOT NULL,
    PRIMARY KEY (question_id, paper_id)
);

CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX papers_conference_idx ON papers(conference);
CREATE INDEX papers_category_idx ON papers(category);
CREATE INDEX papers_cluster_idx ON papers(cluster_id);
CREATE INDEX papers_category_conference_idx ON papers(category, conference);
CREATE INDEX cluster_links_source_idx ON cluster_links(source_cluster_id);
CREATE INDEX paper_neighbors_paper_idx ON paper_neighbors(paper_id);
CREATE INDEX questions_category_idx ON questions(category);
CREATE INDEX questions_status_idx ON questions(status);
CREATE INDEX question_papers_paper_idx ON question_papers(paper_id);
"""


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Apply fast build pragmas and create all tables, FTS5 indexes, and secondary indexes."""
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.executescript(SCHEMA_SQL)
