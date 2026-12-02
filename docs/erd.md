# Database ERD

The PostgreSQL schema at Alembic head `b9c7d3e6f0a4` (2026-12-01). The source
of truth is `backend/app/models/`; update this file in the same commit as any
migration. The editable diagram is the "ERD" page of the team's UniVerse
Figma file, and `erd.png` is an export of that page for the report. Change
this file first, then the Figma page and `erd.png` if they are needed.

![UniVerse database ERD](erd.png)

```mermaid
erDiagram
    users {
        int id PK
        string username UK "max 50"
        string email UK "nullable"
        string hashed_password "bcrypt"
        enum role "admin, security_operator, ai_service"
        bool is_active
        bool is_pending "account request waiting for an admin"
        datetime password_reset_requested_at "nullable"
        datetime password_changed_at "older tokens rejected"
        datetime created_at
    }
    cameras {
        int id PK
        string name
        string location "nullable"
        string stream_source "webcam index, file or RTSP URL"
        enum status "online, offline, unknown"
        datetime last_seen_at "nullable, last heartbeat"
        datetime created_at
    }
    camera_settings {
        int id PK
        int camera_id FK,UK
        float roi_x1 "restricted area, 0-1 of frame"
        float roi_y1
        float roi_x2
        float roi_y2
        float loiter_seconds
        float tamper_motion_threshold
        float tamper_covered_brightness_ratio
        float tamper_covered_sharpness_ratio
        float tamper_defocus_sharpness_ratio
        float face_match_threshold "cosine similarity"
        int crowd_threshold "0 = off"
        float running_speed "0 = off"
        float abandoned_seconds "0 = off"
        float fall_seconds "0 = off"
        bool schedule_enabled
        string schedule_start "HH:MM"
        string schedule_end "HH:MM"
        string schedule_days "0 = Monday"
        datetime updated_at
    }
    people {
        int id PK
        string name
        string notes "nullable"
        bool is_active
        bool is_blocked "watchlist"
        int last_seen_camera_id FK "nullable"
        datetime last_seen_at "nullable"
        datetime created_at
    }
    face_embeddings {
        int id PK
        int person_id FK
        json embedding "512 floats, ArcFace"
        string image_file "nullable, face thumbnail"
        datetime created_at
    }
    alerts {
        int id PK
        int camera_id FK
        int incident_id FK "nullable"
        string alert_type "ROI_ENTRY, LOITERING, TAMPER_..."
        string priority "low, medium, high"
        string message
        json extra_data "nullable"
        datetime triggered_at "activity start"
        bool ongoing "activity still going on"
        datetime ended_at "nullable, activity end"
        json events "nullable, timeline of detections"
        string review_status "nullable: confirmed, false_alarm"
        int reviewed_by FK "nullable"
        datetime reviewed_at "nullable"
    }
    alert_clips {
        int id PK
        int alert_id FK,UK
        string file_name "MP4 or WebM"
        string poster_name "JPEG"
        float duration_seconds
        float event_seconds "where the activity starts"
        datetime created_at
    }
    alert_images {
        int id PK
        int alert_id FK
        string file_name "JPEG, alerts older than clips"
        datetime captured_at
    }
    incidents {
        int id PK
        int camera_id FK
        string title
        string description "nullable"
        string status "open, acknowledged, resolved"
        string priority "low, medium, high"
        int acknowledged_by FK "nullable"
        datetime acknowledged_at "nullable"
        int resolved_by FK "nullable"
        datetime resolved_at "nullable"
        datetime created_at
        datetime updated_at
    }
    audit_logs {
        int id PK
        int actor_id FK "nullable"
        string actor_username "snapshot"
        string action "e.g. auth.login_failed"
        string target_type "nullable"
        int target_id "nullable, no FK"
        json details "nullable"
        string ip_address "nullable"
        datetime created_at
    }

    cameras ||--o| camera_settings : "configured by"
    cameras ||--o{ alerts : raises
    cameras ||--o{ incidents : "has"
    cameras |o--o{ people : "last saw"
    people ||--o{ face_embeddings : "registered with"
    alerts ||--o| alert_clips : "evidence video"
    alerts ||--o{ alert_images : "evidence photos"
    incidents |o--o{ alerts : "promoted from"
    users |o--o{ alerts : reviews
    users |o--o{ incidents : acknowledges
    users |o--o{ incidents : resolves
    users |o--o{ audit_logs : "acts in"
```

## Notes

- **Activities.** One alert is one activity: several detections of one kind
  less than 10 seconds apart. Its detections are the `alerts.events` JSON
  array (`at_seconds`, `alert_type`, `priority`, `message`), not a separate
  table, so the diagram shows them as a column.
- **Evidence.** New alerts have at most one `alert_clips` row (the video of
  the whole activity). `alert_images` holds photos of alerts raised before
  videos existed. The files themselves are on disk under `MEDIA_DIR`; the
  rows hold only file names.
- **Human review.** An alert becomes an incident only when an operator
  promotes it (`alerts.incident_id`). Alerts are never promoted
  automatically.
- **Deletes.** Deleting a camera deletes its settings, alerts and incidents
  (`ON DELETE CASCADE`). Deleting an alert deletes its clip and photos.
  Deleting a person deletes their face embeddings. Deleting a user sets
  `alerts.reviewed_by` and `audit_logs.actor_id` to NULL; `audit_logs`
  keeps `actor_username`. A user who acknowledged or resolved an incident
  can't be deleted (the API refuses; deactivate them instead).
- **Audit log targets.** `target_type` + `target_id` point at any table
  (camera, person, alert, ...), so they have no foreign key.
- **Enums.** `users.role` and `cameras.status` are PostgreSQL enums.
  `alert_type`, `priority` and `status` are strings, so new detection types
  need no migration.
