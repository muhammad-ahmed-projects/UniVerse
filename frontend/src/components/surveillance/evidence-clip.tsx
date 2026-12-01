import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { useAuthedImage } from "@/hooks/use-authed-image";
import { useNow } from "@/hooks/use-now";
import { DownloadIcon, PlayIcon } from "@/icons";
import {
  type AlertClip,
  type AlertImage,
  alertClipPath,
  alertClipPosterPath,
  alertTypeLabel,
  formatDuration,
} from "@/services";
import { useRef, useState } from "react";
import { AuthedImage } from "./authed-image";
import { EvidenceThumbnails } from "./evidence-gallery";

// The clip arrives once the activity is over and the video is uploaded;
// after this long without one, there isn't going to be one.
const RECORDING_WINDOW_MS = 30_000;

/** An alert's/incident's evidence: its video clips, or the snapshots of an
 * alert from before clips existed. */
export function Evidence({
  clips,
  images,
  title,
  ongoing = false,
  endedAt,
}: {
  clips: AlertClip[];
  images: AlertImage[];
  title: string;
  /** The activity is still going on, so its video is being recorded. */
  ongoing?: boolean;
  /** Set for alerts: shows "Saving" while the clip is on its way. */
  endedAt?: string;
}) {
  const now = useNow(5000);
  const [open, setOpen] = useState<AlertClip | null>(null);

  if (clips.length === 0) {
    if (images.length > 0)
      return <EvidenceThumbnails images={images} title={title} />;
    const saving =
      endedAt !== undefined &&
      now - new Date(endedAt).getTime() < RECORDING_WINDOW_MS;
    return (
      <span className="text-xs text-gray-400 dark:text-gray-500">
        {ongoing ? "Recording…" : saving ? "Saving video…" : "No video"}
      </span>
    );
  }

  return (
    <>
      <div className="flex items-center gap-1.5">
        {clips.map((clip) => (
          <button
            key={clip.id}
            type="button"
            onClick={() => setOpen(clip)}
            className="relative shrink-0 overflow-hidden rounded-md ring-brand-500 outline-none hover:ring-2 focus-visible:ring-2"
            aria-label={`Play evidence video, ${Math.round(clip.duration_seconds)} seconds`}
          >
            <AuthedImage
              path={alertClipPosterPath(clip)}
              alt="Evidence video"
              className="h-12 w-20 object-cover"
            />
            <span className="absolute inset-0 flex items-center justify-center bg-black/25">
              <PlayIcon className="size-5 text-white" />
            </span>
            <span className="absolute end-1 bottom-1 rounded bg-black/70 px-1 text-[10px] leading-4 text-white">
              {formatDuration(clip.duration_seconds)}
            </span>
          </button>
        ))}
      </div>
      <Dialog
        open={open !== null}
        onOpenChange={(next) => {
          if (!next) setOpen(null);
        }}
      >
        <DialogContent className="max-w-[calc(100%-2rem)] sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            {open && (
              <DialogDescription>
                {formatDuration(open.duration_seconds)} video. The activity
                starts at {open.event_seconds.toFixed(1)} s.
              </DialogDescription>
            )}
          </DialogHeader>
          {open && <ClipPlayer key={open.id} clip={open} />}
        </DialogContent>
      </Dialog>
    </>
  );
}

/** "1:05" */
const clock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

function ClipPlayer({ clip }: { clip: AlertClip }) {
  const player = useRef<HTMLVideoElement>(null);
  // The same authenticated-blob loader as images: <video> can't send a token.
  const video = useAuthedImage(alertClipPath(clip));

  if (video.status === "error") {
    return (
      <p className="flex aspect-video w-full items-center justify-center rounded-lg bg-gray-100 text-sm text-gray-500 dark:bg-white/5 dark:text-gray-400">
        This video isn't available any more.
      </p>
    );
  }
  if (video.status === "loading") {
    return (
      <div className="flex aspect-video w-full items-center justify-center rounded-lg bg-gray-900">
        <Spinner className="size-6" />
      </div>
    );
  }
  return (
    <>
      <video
        ref={player}
        src={video.src}
        controls
        autoPlay
        muted
        playsInline
        className="aspect-video w-full rounded-lg bg-black object-contain"
      />
      {clip.events.length > 0 && (
        <ul
          aria-label="Detections in this video"
          className="custom-scrollbar max-h-40 space-y-1 overflow-y-auto"
        >
          {clip.events.map((event, i) => {
            const at = Math.min(
              clip.event_seconds + event.at_seconds,
              clip.duration_seconds,
            );
            return (
              <li key={i}>
                <button
                  type="button"
                  onClick={() => {
                    if (player.current) player.current.currentTime = at;
                  }}
                  className="flex w-full gap-3 rounded-md px-2 py-1 text-start text-sm hover:bg-gray-100 dark:hover:bg-white/5"
                >
                  <span className="w-10 shrink-0 font-medium text-brand-500 tabular-nums">
                    {clock(at)}
                  </span>
                  <span className="shrink-0 text-gray-800 dark:text-white/90">
                    {alertTypeLabel(event.alert_type)}
                  </span>
                  <span className="truncate text-gray-500 dark:text-gray-400">
                    {event.message}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <DialogFooter>
        <Button
          variant="outline"
          nativeButton={false}
          render={
            <a
              href={video.src}
              download={`alert-${clip.alert_id}.${video.type === "video/mp4" ? "mp4" : "webm"}`}
            />
          }
        >
          <DownloadIcon className="size-4" /> Download
        </Button>
      </DialogFooter>
    </>
  );
}
