import { apiClient } from "./api-client";

export interface CameraSettings {
  camera_id: number;
  roi_x1: number;
  roi_y1: number;
  roi_x2: number;
  roi_y2: number;
  loiter_seconds: number;
  tamper_motion_threshold: number;
  tamper_covered_brightness_ratio: number;
  tamper_covered_sharpness_ratio: number;
  tamper_defocus_sharpness_ratio: number;
  /** Cosine similarity (0.2-0.9) a face needs to match a registered person. */
  face_match_threshold: number;
  /** Unusual activity; 0 turns a rule off. */
  crowd_threshold: number;
  running_speed: number;
  abandoned_seconds: number;
  fall_seconds: number;
  /** When the restricted-area rules are on; off = always. Times are "HH:MM". */
  schedule_enabled: boolean;
  schedule_start: string;
  schedule_end: string;
  /** Weekdays the window starts on, "0" = Monday. */
  schedule_days: string;
}

export type CameraSettingsInput = Omit<CameraSettings, "camera_id">;

export const cameraSettingsApi = {
  get: (cameraId: number) =>
    apiClient.get<CameraSettings>(`/cameras/${cameraId}/settings`),
  update: (cameraId: number, input: CameraSettingsInput) =>
    apiClient.put<CameraSettings>(`/cameras/${cameraId}/settings`, input),
};
