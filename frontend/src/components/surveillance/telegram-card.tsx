import { ComponentCard } from "@/components/shared/component-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { toast } from "@/components/ui/toast-manager";
import { ApiError, type TelegramStatus, notificationsApi } from "@/services";
import { useEffect, useState } from "react";

/** Phone alerts through a Telegram bot: state and a test button (admin only). */
export function TelegramCard() {
  const [status, setStatus] = useState<TelegramStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const [isSending, setIsSending] = useState(false);

  useEffect(() => {
    notificationsApi
      .telegram()
      .then(setStatus)
      .catch(() => setFailed(true));
  }, []);

  const test = async () => {
    setIsSending(true);
    try {
      await notificationsApi.testTelegram();
      toast.success("Test message sent", "Check Telegram on your phone.");
    } catch (err) {
      toast.error(
        "Couldn't send the test message",
        err instanceof ApiError ? err.message : undefined,
      );
    } finally {
      setIsSending(false);
    }
  };

  return (
    <div className="mt-6">
      <ComponentCard
        title="Phone alerts (Telegram)"
        description="Sends important alerts to a Telegram chat. The bot token and chat ID are set in backend/.env."
      >
        {failed ? (
          <p className="text-sm text-red-600 dark:text-red-400">
            Couldn't load the notification settings.
          </p>
        ) : status === null ? (
          <Spinner className="size-5" />
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 text-sm text-gray-500 dark:text-gray-400">
              <Badge color={status.configured ? "success" : "gray"}>
                {status.configured ? "on" : "not set up"}
              </Badge>
              {status.configured ? (
                <span>
                  Alerts of {status.min_priority} priority
                  {status.min_priority === "high" ? "" : " or higher"},{" "}
                  {status.sends_photos ? "with a photo." : "text only."}
                </span>
              ) : (
                <span>
                  Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID, then restart the
                  backend.
                </span>
              )}
            </div>
            <Button
              variant="outline"
              disabled={!status.configured || isSending}
              onClick={() => void test()}
            >
              {isSending ? <Spinner /> : "Send test message"}
            </Button>
          </div>
        )}
      </ComponentCard>
    </div>
  );
}
