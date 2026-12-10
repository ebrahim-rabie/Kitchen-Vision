# Data Directory

No private footage, RTSP credentials, snapshots, or model weights are committed to Git.

Local layout:

```text
data/
  footage/       authorized source clips, ignored by Git
  snapshots/     retained evidence, ignored by Git
  events.jsonl   synthetic replay output, ignored by Git
```

Use `configs/cameras.example.yaml` and secret references such as `KV_CAM_PILOT_01_RTSP`. Never put an RTSP URL with credentials in a committed file.
