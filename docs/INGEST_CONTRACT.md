# Mirage ingest contract

Mirage sends poses and IMU samples only. Balise's
[API page](https://github.com/b-rine/balise/blob/main/docs/API.md) covers the other streams.

## Authentication and errors

Use JSON bodies with `Content-Type: application/json`. Mirage sends `X-API-Key`
when given a key. Balise and Phare require it on all run and stream routes.
`GET /health` needs no key and returns 200 with `{"status":"ok"}`.

| Status | When |
|---|---|
| 401 | Missing or invalid API key on a protected route |
| 404 | Valid request for a run that does not exist |
| 422 | Invalid record, empty batch, invalid batch UUID or missing required field |

## Create a run

`POST /runs` requires a string `platform` and a `source_type` of `sim` or `real`.
Mirage uses `sim` and puts the scenario in `config_json`. The example uses an
empty object. Both `config_json` (object) and `git_commit` (string) may be
omitted or null.

```json
{"platform":"mirage-sim","source_type":"sim","config_json":{},"git_commit":null}
```

Return 201 with a run object. Mirage reads the integer `id` for subsequent URLs.

```json
{
  "id": 1, "started_at": "2026-12-24T12:00:00Z", "ended_at": null,
  "platform": "mirage-sim", "source_type": "sim", "config_json": {},
  "git_commit": null, "ground_truth_end_pose_json": null
}
```

## Write a batch

`POST /runs/{id}/poses` takes position in metres and a quaternion in w, x, y, z order.
An optional `cov_json` object may be null.

```json
{
  "batch_id": "c437cfcd-5bcb-41c2-b0fe-1970df882521",
  "records": [
    {"seq":0,"t":0,"x":0,"y":0,"z":0,"qw":1,"qx":0,"qy":0,"qz":0}
  ]
}
```

`POST /runs/{id}/imu` takes acceleration in m/s² and angular velocity in rad/s.
Mirage reports acceleration in the body frame (x forward, y left, z up)
without gravity. Rotate by the pose yaw to recover world-frame acceleration.

```json
{
  "batch_id": "edc59c52-bba8-4b4d-b68c-040c64150ca3",
  "records": [
    {"seq":0,"t":0,"ax":0,"ay":0,"az":0,"gx":0,"gy":0,"gz":0}
  ]
}
```

Each `records` array must be non-empty. All fields shown are required.
`seq` is a signed 32-bit integer. Mirage starts it at zero in each batch.
`t` is seconds relative to the run start and may be negative.
Time and all measurements must be finite numbers.

Use a fresh UUID for each new batch within a run and stream. Keep it on retry.
Validate the full batch before checking for a duplicate. Store the batch key
and all rows atomically.

| Result | Status | Response |
|---|---|---|
| New key, all rows stored | 202 | `{"status":"accepted"}` |
| Same run, stream and batch ID, no rows added | 202 | `{"status":"duplicate"}` |

Reusing a key with changed but valid records discards the new data.

## End a run

`PATCH /runs/{id}` with `{"mark_ended":true}` sets `ended_at` to the server time.
Return 200 with the updated run object in the [creation response format](#create-a-run).

## Read raw samples

`GET /runs/{id}/poses` and `GET /runs/{id}/imu` return 200 with a JSON array
or `[]` for an empty stream. Sort by ascending `t`, then ascending row `id`.
Include integer `id` and `run_id`. Omit `seq` and `batch_id`.

Pose response

```json
[{"id":1,"run_id":1,"t":0,"x":0,"y":0,"z":0,"qw":1,"qx":0,"qy":0,"qz":0,"cov_json":null}]
```

IMU response

```json
[{"id":1,"run_id":1,"t":0,"ax":0,"ay":0,"az":0,"gx":0,"gy":0,"gz":0}]
```

## Live test coverage

The [live tests](../tests/test_integration.py) send both streams and count
poses after a duplicate resend, a simulated drop and late delivery.
The drop and late tests also check that pose timestamps are unique.
They sort locally, so they cannot detect a wrong response order.
The tests do not read back IMU data, compare batch response bodies,
assert exact success codes or exercise error responses.

## Not specified

Error bodies, request size limits, whether reads without a limit are capped,
and type coercion are outside this contract.
