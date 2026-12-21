# Boot-scale regression

The check runs a locally built Linux boot-service image with 10,000 synthetic
Node files in a private Docker volume. It reads the inventory back through
`/nodes` and exercises the public `/bootscript` endpoint. Each script must
contain the expected xname, NID and kernel. The job measures one cold boot and
128 distinct first boots spread across the inventory with four clients. It
then edits the configuration through the API and checks the kernel for a node
first served within the five-second snapshot window. The case fails if that
node still receives the old kernel after the window.

The synthetic xnames use `x<cabinet>c0s<slot>b0n0` with sixteen slots per
cabinet. NIDs start at one and MACs use the 02:00:00 prefix. The service runs
on container port 8080 with a randomly assigned loopback-only host port,
locally generated data, disabled auth and a 2 GiB container memory limit.
The harness owns its container and anonymous data volume and removes both
after each run. It reads the service cgroup's peak memory on Linux. Local VM
Docker engines require an image containing `cat` and a cgroup v2 kernel with
`memory.peak`. Configuration/kernel URLs use the reserved example.invalid domain.

Run the check against an available local image:

```sh
python3 tests/boot_scale/run.py --image "$BOOT_IMAGE" --output logs/boot-scale/result.json
```

The JSON records the immutable image ID, actual completed warm requests,
latency percentiles, throughput, memory peak and restarts. An error returns a
nonzero exit. The tested inventory sizes are 1,000 and 10,000, with one or four
clients. Seeding and the inventory read-back are outside of the timed request
window. This qualifies boot-service delivery against a file-backed inventory;
full-stack startup and simultaneous hardware boot qualification are separate.

Boot-service PR workflows can call `.github/workflows/boot-scale.yml` at a
pinned sandbox SHA, passing that SHA as `sandbox_revision` and the candidate
merge SHA as `boot_revision`. The job builds the exact checkout locally with
the candidate release Dockerfile. Fork PRs need read-only access and no image
publication. Sandbox PRs that touch the harness run against the pinned v0.4.0
boot-service baseline. Manual runs may specify a different boot-service SHA.
