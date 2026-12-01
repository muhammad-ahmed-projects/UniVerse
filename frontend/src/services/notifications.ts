import { apiClient } from "./api-client";

export interface TelegramStatus {
  configured: boolean;
  min_priority: "low" | "medium" | "high";
  sends_photos: boolean;
}

/** Admin only. The bot token lives in backend/.env and is never returned. */
export const notificationsApi = {
  telegram: () => apiClient.get<TelegramStatus>("/notifications/telegram"),
  testTelegram: () =>
    apiClient.post<{ sent: boolean }>("/notifications/telegram/test"),
};
