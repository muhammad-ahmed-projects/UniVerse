from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CameraSettingsUpdate(BaseModel):
    roi_x1: float = Field(ge=0.0, le=1.0, default=0.5)
    roi_y1: float = Field(ge=0.0, le=1.0, default=0.0)
    roi_x2: float = Field(ge=0.0, le=1.0, default=1.0)
    roi_y2: float = Field(ge=0.0, le=1.0, default=1.0)
    loiter_seconds: float = Field(gt=0, le=3600, default=5.0)
    tamper_motion_threshold: float = Field(gt=0, le=255, default=25.0)
    tamper_covered_brightness_ratio: float = Field(gt=0, le=1, default=0.4)
    tamper_covered_sharpness_ratio: float = Field(gt=0, le=1, default=0.3)
    tamper_defocus_sharpness_ratio: float = Field(gt=0, le=1, default=0.35)
    face_match_threshold: float = Field(ge=0.2, le=0.9, default=0.45)
    # Unusual activity; 0 turns a rule off.
    crowd_threshold: int = Field(ge=0, le=100, default=5)
    running_speed: float = Field(ge=0, le=5, default=0.6)
    abandoned_seconds: float = Field(ge=0, le=3600, default=30.0)
    fall_seconds: float = Field(ge=0, le=60, default=2.0)

    # When the restricted-area rules are on. An end before the start runs past midnight.
    schedule_enabled: bool = False
    schedule_start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", default="18:00")
    schedule_end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", default="08:00")
    schedule_days: str = Field(pattern=r"^[0-6]{1,7}$", default="0123456")

    @field_validator("schedule_days")
    @classmethod
    def unique_days(cls, value: str) -> str:
        return "".join(sorted(set(value)))

    @model_validator(mode="after")
    def check_roi_ordering(self) -> "CameraSettingsUpdate":
        if self.roi_x1 >= self.roi_x2 or self.roi_y1 >= self.roi_y2:
            raise ValueError("roi_x1/roi_y1 must be less than roi_x2/roi_y2")
        return self


class CameraSettingsOut(CameraSettingsUpdate):
    model_config = ConfigDict(from_attributes=True)

    camera_id: int
