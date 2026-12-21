# Boot-service performance qualification

The **Boot inventory performance** workflow runs nightly against boot-service main. You can also start it manually with a full boot-service commit or call it from a boot-service release workflow using `candidate_sha` and `sandbox_revision`. Pass the same sandbox commit as the reusable workflow's `@ref`. Each run records the exact boot-service and sandbox revisions and the locally built image ID.

Set the Actions variable `BOOT_SCALE_BASELINE_IMAGE` in the calling repository to an approved `ghcr.io/openchami/boot-service@sha256:…` image. You can override it with the `baseline_image` input for one run. Use the digest of a previously qualified build. With no baseline configured the workflow records a **candidate calibration**, still requiring all correctness checks. The first candidate that maintainers qualify and publish can supply the baseline for later releases.

The job uses one Ubuntu runner. Both images execute sequentially with a fresh container and file store for each combination of 1,000 and 10,000 registered nodes with one and four clients. Each case measures a cold boot followed by 128 distinct first boots against warmed inventory. The sandbox checks the script contents and a configuration edit with the same harness used on PRs. A failed case stops further runs of that image; the other image can still produce evidence.

The Actions summary lists cold latency, warm p95 and p99, warm throughput, peak container memory and the p95 ratio to the baseline at matching inventory size and concurrency. The JSON artifacts include the workload counts and provenance. Correctness, required sample counts, container restarts and missing metrics gate qualification.

After collecting a distribution across independent hosted runs, set `BOOT_SCALE_MAX_P95_RATIO` in the caller to a positive finite candidate/baseline ratio. A value of `1.5`, for example, allows up to a 50% increase at each matching inventory size and client count. A budget requires a baseline digest. Leave the variable unset during calibration. The report identifies every row exceeding the budget and retains the raw measurements on failure.
