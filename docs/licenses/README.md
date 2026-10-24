# Creative Trader license record

## Source

- Original file: `/storage/emulated/0/License.txt`
- Received from: the InvestOwl user on 2026-10-24
- Archived copy: [`CREATIVE_TRADER_LICENSE.txt`](./CREATIVE_TRADER_LICENSE.txt)

## What the document grants

The agreement identifies Argha Jonatan Karo Karo as licensor and Arya Rifky as
licensee. It grants a full, perpetual, worldwide, transferable license over the
Creative Trader application, including:

- source code, existing and future;
- features and functionality;
- related data, databases, configuration, documentation, and supporting assets;
- the right to use, modify, copy, distribute, publish, and develop the
  application for any purpose, without royalties or compensation.

## Provenance caveat

The document has blank `[tanggal]` and `[kota]` fields and the signature blocks
contain typed names rather than handwritten signatures or digital signatures.
It should therefore be treated as the user's recorded grant of rights, not as a
notarised legal opinion.

Recommended follow-up: complete the date and place, sign both copies, and retain
the signed originals. This repository does not provide legal advice.

## How InvestOwl uses the grant

- The Creative Trader snapshot lives in `/root/ct-recon`.
- Snapshot data is imported into the isolated PostgreSQL schema `ct_baseline`.
- `ct_baseline` is read-only for application code and is **not** used by the
  signal pipeline, model thresholds, or retraining jobs.
- The license does not change the existing InvestOwl authentication gate or the
  manual post-close operating model.
