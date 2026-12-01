import { ComponentCard } from "@/components/shared/component-card";
import { PageBreadcrumb } from "@/components/shared/page-breadcrumb";
import { PageMeta } from "@/components/shared/page-meta";
import { Button } from "@/components/ui/button";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { toast } from "@/components/ui/toast-manager";
import { TelegramCard } from "@/components/surveillance/telegram-card";
import { useAuth } from "@/contexts";
import {
  ApiError,
  type Camera,
  type CameraSettingsInput,
  camerasApi,
  cameraSettingsApi,
} from "@/services";
import { useEffect, useState } from "react";

const DEFAULTS: CameraSettingsInput = {
  roi_x1: 0.5,
  roi_y1: 0.0,
  roi_x2: 1.0,
  roi_y2: 1.0,
  loiter_seconds: 5.0,
  tamper_motion_threshold: 25.0,
  tamper_covered_brightness_ratio: 0.4,
  tamper_covered_sharpness_ratio: 0.3,
  tamper_defocus_sharpness_ratio: 0.35,
  face_match_threshold: 0.45,
  crowd_threshold: 5,
  running_speed: 0.6,
  abandoned_seconds: 30,
  fall_seconds: 2,
  schedule_enabled: false,
  schedule_start: "18:00",
  schedule_end: "08:00",
  schedule_days: "0123456",
};

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function NumberField({
  label,
  value,
  onChange,
  step = 0.05,
  min = 0,
  max = 1,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  step?: number;
  min?: number;
  max?: number;
}) {
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <Input
        type="number"
        step={step}
        min={min}
        max={max}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </Field>
  );
}

export default function SettingsPage() {
  const { user } = useAuth();
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [selectedCameraId, setSelectedCameraId] = useState<string>("");
  const [form, setForm] = useState<CameraSettingsInput>(DEFAULTS);
  const [isLoading, setIsLoading] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const selectCamera = (cameraId: string) => {
    setSelectedCameraId(cameraId);
    if (!cameraId) return;
    setIsLoading(true);
    setLoadError(null);
    cameraSettingsApi
      .get(Number(cameraId))
      .then((settings) => setForm(settings))
      .catch((err: unknown) =>
        setLoadError(
          err instanceof ApiError ? err.message : "Failed to load settings",
        ),
      )
      .finally(() => setIsLoading(false));
  };

  useEffect(() => {
    camerasApi
      .list()
      .then((list) => {
        setCameras(list);
        if (list.length > 0) selectCamera(String(list[0].id));
      })
      .catch((err: unknown) =>
        setLoadError(
          err instanceof ApiError ? err.message : "Failed to load cameras",
        ),
      );
  }, []);

  const update = <K extends keyof CameraSettingsInput>(
    key: K,
    value: CameraSettingsInput[K],
  ) => setForm((prev) => ({ ...prev, [key]: value }));

  const handleSave = async () => {
    setIsSaving(true);
    try {
      await cameraSettingsApi.update(Number(selectedCameraId), form);
      const cameraName = cameras.find(
        (c) => String(c.id) === selectedCameraId,
      )?.name;
      toast.success(
        "Settings saved",
        `Restart ${cameraName ?? "this camera"}'s detection scripts to apply them.`,
      );
    } catch (err) {
      toast.error(
        "Couldn't save settings",
        err instanceof ApiError ? err.message : undefined,
      );
    } finally {
      setIsSaving(false);
    }
  };

  const isReadOnly = user?.role !== "admin";

  return (
    <div>
      <PageMeta
        title="Settings | UniVerse"
        description="Per-camera ROI, loitering, and tamper thresholds"
      />
      <PageBreadcrumb pageTitle="Settings" />

      <ComponentCard
        title="Detection Settings"
        description="ROI zone, loitering threshold, and tamper sensitivity per camera. Detection scripts read these when they start, so restart a camera's detection process to apply changes."
      >
        <div className="mb-6 max-w-xs">
          <Field>
            <FieldLabel>Camera</FieldLabel>
            <Select
              value={selectedCameraId}
              onValueChange={(v) => selectCamera(v ?? "")}
            >
              <SelectTrigger>
                <SelectValue placeholder="Select a camera">
                  {(value: string) =>
                    cameras.find((c) => String(c.id) === value)?.name ??
                    "Select a camera"
                  }
                </SelectValue>
              </SelectTrigger>
              <SelectContent>
                {cameras.map((camera) => (
                  <SelectItem key={camera.id} value={String(camera.id)}>
                    {camera.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
        </div>

        {loadError && (
          <div className="mb-4 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-600 dark:bg-red-500/10 dark:text-red-400">
            {loadError}
          </div>
        )}

        {isLoading ? (
          <div className="flex justify-center py-12">
            <Spinner className="size-6" />
          </div>
        ) : !selectedCameraId ? (
          <p className="py-12 text-center text-sm text-gray-500 dark:text-gray-400">
            No cameras registered yet — add one from the Cameras page first.
          </p>
        ) : (
          <fieldset
            disabled={isReadOnly}
            className="space-y-8 disabled:opacity-60"
          >
            <div>
              <h4 className="mb-3 text-sm font-semibold text-gray-800 dark:text-white/90">
                Restricted Area (ROI)
              </h4>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <NumberField
                  label="X1"
                  value={form.roi_x1}
                  onChange={(v) => update("roi_x1", v)}
                />
                <NumberField
                  label="Y1"
                  value={form.roi_y1}
                  onChange={(v) => update("roi_y1", v)}
                />
                <NumberField
                  label="X2"
                  value={form.roi_x2}
                  onChange={(v) => update("roi_x2", v)}
                />
                <NumberField
                  label="Y2"
                  value={form.roi_y2}
                  onChange={(v) => update("roi_y2", v)}
                />
              </div>
              <p className="mt-1.5 text-xs text-gray-400">
                Fractions of frame size (0.0-1.0). X1/Y1 must be less than
                X2/Y2.
              </p>
            </div>

            <div>
              <h4 className="mb-3 text-sm font-semibold text-gray-800 dark:text-white/90">
                Restricted Area Schedule
              </h4>
              <Field orientation="horizontal" className="mb-3">
                <Switch
                  checked={form.schedule_enabled}
                  onCheckedChange={(v) => update("schedule_enabled", v)}
                  disabled={isReadOnly}
                />
                <FieldLabel className="font-normal">
                  Only alert at certain times
                </FieldLabel>
              </Field>
              {form.schedule_enabled && (
                <div className="flex flex-wrap items-end gap-4">
                  <Field className="w-36">
                    <FieldLabel>From</FieldLabel>
                    <Input
                      type="time"
                      value={form.schedule_start}
                      onChange={(e) => update("schedule_start", e.target.value)}
                    />
                  </Field>
                  <Field className="w-36">
                    <FieldLabel>To</FieldLabel>
                    <Input
                      type="time"
                      value={form.schedule_end}
                      onChange={(e) => update("schedule_end", e.target.value)}
                    />
                  </Field>
                  <div className="flex flex-wrap gap-1.5">
                    {WEEKDAYS.map((label, i) => {
                      const on = form.schedule_days.includes(String(i));
                      return (
                        <Button
                          key={label}
                          size="sm"
                          variant={on ? "default" : "outline"}
                          aria-pressed={on}
                          onClick={() =>
                            update(
                              "schedule_days",
                              on
                                ? form.schedule_days.replace(String(i), "")
                                : form.schedule_days + String(i),
                            )
                          }
                        >
                          {label}
                        </Button>
                      );
                    })}
                  </div>
                </div>
              )}
              <p className="mt-1.5 text-xs text-gray-400">
                When restricted-area and loitering alerts are on. If "To" is
                earlier than "From", the window runs past midnight and belongs
                to the day it starts on. Other alerts are not affected.
              </p>
            </div>

            <div>
              <h4 className="mb-3 text-sm font-semibold text-gray-800 dark:text-white/90">
                Loitering
              </h4>
              <div className="max-w-xs">
                <NumberField
                  label="Loiter threshold (seconds)"
                  value={form.loiter_seconds}
                  onChange={(v) => update("loiter_seconds", v)}
                  step={1}
                  min={1}
                  max={3600}
                />
              </div>
            </div>

            <div>
              <h4 className="mb-3 text-sm font-semibold text-gray-800 dark:text-white/90">
                Tamper Sensitivity
              </h4>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <NumberField
                  label="Motion threshold"
                  value={form.tamper_motion_threshold}
                  onChange={(v) => update("tamper_motion_threshold", v)}
                  step={1}
                  min={1}
                  max={255}
                />
                <NumberField
                  label="Covered: brightness ratio"
                  value={form.tamper_covered_brightness_ratio}
                  onChange={(v) => update("tamper_covered_brightness_ratio", v)}
                />
                <NumberField
                  label="Covered: sharpness ratio"
                  value={form.tamper_covered_sharpness_ratio}
                  onChange={(v) => update("tamper_covered_sharpness_ratio", v)}
                />
                <NumberField
                  label="Defocus: sharpness ratio"
                  value={form.tamper_defocus_sharpness_ratio}
                  onChange={(v) => update("tamper_defocus_sharpness_ratio", v)}
                />
              </div>
            </div>

            <div>
              <h4 className="mb-3 text-sm font-semibold text-gray-800 dark:text-white/90">
                Face Recognition
              </h4>
              <div className="max-w-xs">
                <NumberField
                  label="Match threshold"
                  value={form.face_match_threshold}
                  onChange={(v) => update("face_match_threshold", v)}
                  step={0.01}
                  min={0.2}
                  max={0.9}
                />
              </div>
              <p className="mt-1.5 text-xs text-gray-400">
                Similarity (0.20-0.90) a face needs to count as a registered
                person. Higher means fewer wrong matches but more "Unknown"
                labels. 0.45 is a good start.
              </p>
            </div>

            <div>
              <h4 className="mb-3 text-sm font-semibold text-gray-800 dark:text-white/90">
                Unusual Activity
              </h4>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <NumberField
                  label="Crowd: people"
                  value={form.crowd_threshold}
                  onChange={(v) => update("crowd_threshold", Math.round(v))}
                  step={1}
                  min={0}
                  max={100}
                />
                <NumberField
                  label="Running: speed"
                  value={form.running_speed}
                  onChange={(v) => update("running_speed", v)}
                  step={0.1}
                  min={0}
                  max={5}
                />
                <NumberField
                  label="Unattended bag (s)"
                  value={form.abandoned_seconds}
                  onChange={(v) => update("abandoned_seconds", v)}
                  step={5}
                  min={0}
                  max={3600}
                />
                <NumberField
                  label="Fall: lying (s)"
                  value={form.fall_seconds}
                  onChange={(v) => update("fall_seconds", v)}
                  step={0.5}
                  min={0}
                  max={60}
                />
              </div>
              <p className="mt-1.5 text-xs text-gray-400">
                Crowd: this many people in view at once. Running: speed in frame
                widths per second (0.6 = crossing the picture in under 2
                seconds). Unattended bag: a bag or suitcase still and alone this
                long. Fall: someone who was standing stays lying down this long.
                Set any of them to 0 to turn that alert off. Used by the
                "People, restricted area & unusual activity" analysis.
              </p>
            </div>

            {!isReadOnly && (
              <Button onClick={handleSave} disabled={isSaving}>
                {isSaving ? <Spinner /> : "Save Settings"}
              </Button>
            )}
            {isReadOnly && (
              <p className="text-sm text-gray-400">
                Only admins can change detection settings.
              </p>
            )}
          </fieldset>
        )}
      </ComponentCard>

      {!isReadOnly && <TelegramCard />}
    </div>
  );
}
