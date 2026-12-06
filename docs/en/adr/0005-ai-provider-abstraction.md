# ADR-0005 — AI provider abstraction

**Date:** 2026-08-26 · **Status:** accepted, concrete implementation removed (WP-501,
2026-09-27) · **Spec:** §61, §62, §2

> **Addendum WP-501 (2026-09-27):** The Grow Coach, the only implementation of this
> provider protocol, was removed completely at the user's explicit request,
> including the whole provider layer (`ai.provider.AIProvider`, `ai/providers/`): no
> other feature called a language model. This decision remains valid as an
> architectural guideline for a future AI surface but currently describes no
> running code.

## Context
"Local First" requires the core functionality to run without internet. At the same time,
large language models are available only in the cloud. §61 explicitly demands
provider independence.

## Decision
An `AIProvider` protocol with `analyze()`, `recommend()`, `explain()`, `summarize()`.
Implementations: Ollama (local, reference), Anthropic, OpenAI, Gemini, Custom.
Selection by configuration; several providers can be registered in parallel (e.g. local for
classification, cloud for the assistant).

**Without a configured provider the system stays fully functional**: monitoring,
rule engine, PID, safety, alerts and charts do not depend on AI. If the provider is missing,
only insights, recommendations and the assistant are dropped.

## Consequences
No provider SDK may be imported outside `backend/ai/providers/`.
Prompt templates live versioned in the repo so that response behavior
stays reproducible. Price: the common interface is the lowest common denominator;
provider specifics (e.g. tool-calling details) are encapsulated in the adapter.
