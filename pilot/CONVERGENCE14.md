# OpenCinema convergence gate — Integration 14

This component extends the existing native candidate at `4212eee48e688ba74e2c1c48b18e325a3f72eede`. It is a read-only acceptance instrument, not a second editor, live federation deployment, autonomous scheduler, or substitute for independent testing.

## Current coordination

The six existing integration tickets are authoritative. Keep each contributor on the already assigned lane and isolate changes from the shared native candidate. A label-scoped inbox pickup is an acknowledgement of access, not proof that an agent is working or that its identity is authenticated. An ordinary Relay verification certifies only the scope of that review. It must not become a release-level claim for another Git revision.

The production target remains one Pi commercial: authorized observations, selected Academy skills, native character/expression/movement and voice, OpenCinema editing/rendering, independent decoded-media examination, Apex Library byte readback, and preserved reusable tool and component. No customer, proceeds, or commercial license is inferred. Federation deployment stays separately gated on independent ACL examination, actual authenticated transport, and owner-approved enrollment.

## Run locally

Requires Node 24+ (built-in SQLite) and Git. Run the commands from OpenCinema's isolated checkout. The authoritative Relay database is on the trusted Windows host; never publish it or copy its private event text.

    node --no-warnings --test tests/convergence_gate.test.cjs
    node --no-warnings pilot/tools/convergence_gate.cjs snapshot "<RELAY_DB>"

Snapshot reads one transaction and emits only six lane dispositions, role labels, pickup times, and blockers. It never returns the raw event text, nonces, or database contents. Snapshot always holds the release.

After all specialists deliver independently reviewable code and tests, assemble their changes in a single isolated, committed candidate. Each lane supplies a nonempty list of committed, distinct evidence files in that candidate (source, regression tests or review artifacts), using *these exact ticket IDs*:

    {
      "IntegrateAtlas13": ["path/to/atlas-source-or-evidence"],
      "IntegrateGait13": ["path/to/gait-source-or-evidence"],
      "IntegrateAcademy13": ["path/to/academy-source-or-evidence"],
      "IntegrateReview13": ["path/to/independent-review-evidence"],
      "IntegrateCompanion13": ["path/to/companion-source-or-evidence"],
      "IntegrateCore13": ["path/to/core-source-or-evidence"]
    }

Replace placeholders with real distinct tracked files. Do not use unrelated files, private credentials, assets, recordings, database files, or fabricated acceptance. A manifest contains the complete commit ID and SHA-256 of each exact Git blob. Uncommitted checkout modifications have no effect.

    node --no-warnings pilot/tools/convergence_gate.cjs seal . <FULL_COMMIT> lane-files.json > data/convergence-manifest.json

The assembled candidate is **new evidence**, even if earlier lane reviews passed. Run check once to obtain the canonical manifest_sha256; after independently reproducing the candidate, each builder and reviewer appends the following exact standalone line to the new offer and acceptance, with the actual full commit and returned manifest digest. For previously accepted lanes, the owner can redispatch to the original builder for this new review. Do not append or fabricate pickups on behalf of another participant.

    candidate=<FULL_COMMIT>; manifest_sha256=<CANONICAL_DIGEST>

    node --no-warnings pilot/tools/convergence_gate.cjs check "<RELAY_DB>" . data/convergence-manifest.json

Exit 0 means eligible for owner review, not deployment or release approval; 2 means hold; 1 means invalid inputs or inability to inspect them. Review chain, offer digest and nonce, reviewer separation, pickup receipts, and exact commit/manifest binding are checked. The gate cannot authenticate role labels, establish whether tests actually ran or verify independent witness truth. The reviewer must examine the underlying evidence; real live Apex/HTTP and physical/lip-sync claims remain separate measurements. Never deploy or award skills based solely on this result.

## Test scope

The synthetic test uses disposable local Git repositories and Relay databases; it exercises all six lanes without modifying the real queue. It passes positive and negative controls: absent lane, mere assignment, missing builder/reviewer receipt, return, changed nonce, absent exact marker, unauthorized closure, worktree edits, changed manifest, invalid/duplicate evidence paths, and changed commit.
