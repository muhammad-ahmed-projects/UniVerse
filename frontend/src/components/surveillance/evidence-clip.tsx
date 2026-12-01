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
} from "@/services";
import { useState } from "react";
import { AuthedImage } from "./authed-image";
import { EvidenceThumbnails } from "./evidence-gallery";

// The clip arrives once the seconds after the alert are recorded and
// uploaded; after this long without one, there isn't going to be one.
const RECORDING_WINDOW_MS = 30_000;

/** An alert's/incident's evidence: its video clips, or the snapshots of an
 * alert from before clips existed. */
export function Evidence({
  clips,
  images,
  title,
  triggeredAt,
}: {
  clips: AlertClip[];
  images: AlertImage[];
  title: string;
  /** Set for alerts: shows "Recording" while the clip is on its way. */
  triggeredAt?: string;
}) {
  const now = useNow(5000);
  const [open, setOpen] = useState<AlertClip | null>(null);

  if (clips.length === 0) {
    if (images.length > 0)
      return <EvidenceThumbnails images={images} title={title} />;
    const recording =
      triggeredAt !== undefined &&
      now - new Date(triggeredAt).getTime() < RECORDING_WINDOW_MS;
    return (
      <span className="text-xs text-gray-400 dark:text-gray-500">
        {recording ? "Recording…" : "No video"}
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
              {Math.round(clip.duration_seconds)}s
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
                {open.duration_seconds.toFixed(0)} second video. The alert fired
                at {open.event_seconds.toFixed(1)} s.
              </DialogDescription>
            )}
          </DialogHeader>
          {open && <ClipPlayer key={open.id} clip={open} />}
        </DialogContent>
      </Dialog>
    </>
  );
}

function ClipPlayer({ clip }: { clip: AlertClip }) {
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
        src={video.src}
        controls
        autoPlay
        muted
        playsInline
        className="aspect-video w-full rounded-lg bg-black object-contain"
      />
      <DialogFooter>
        <Button
          variant="outline"
          nativeButton={false}
          render={
            <a href={video.src} download={`alert-${clip.alert_id}.webm`} />
          }
        >
          <DownloadIcon className="size-4" /> Download
        </Button>
      </DialogFooter>
    </>
  );
}
