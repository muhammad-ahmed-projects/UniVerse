import { ComponentCard } from "@/components/shared/component-card";
import { PageBreadcrumb } from "@/components/shared/page-breadcrumb";
import { PageMeta } from "@/components/shared/page-meta";
import { Evidence } from "@/components/surveillance/evidence-clip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { toast } from "@/components/ui/toast-manager";
import { useAlertsSocket } from "@/hooks/use-alerts-socket";
import { HIGHLIGHT_ROW, useHighlight } from "@/hooks/use-highlight";
import { ApiError, type Incident, incidentsApi } from "@/services";
import { useEffect, useState } from "react";

function StatusBadge({ status }: { status: Incident["status"] }) {
  if (status === "open") return <Badge color="error">open</Badge>;
  if (status === "acknowledged")
    return <Badge color="warning">acknowledged</Badge>;
  return <Badge color="success">resolved</Badge>;
}

export default function IncidentsPage() {
  const [incidents, setIncidents] = useState<Incident[] | null>(null);
  const highlight = useHighlight("incident", incidents !== null);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [reportId, setReportId] = useState<number | null>(null);

  const load = () => {
    incidentsApi
      .list()
      .then(setIncidents)
      .catch((err) =>
        setError(
          err instanceof ApiError ? err.message : "Failed to load incidents",
        ),
      );
  };

  useEffect(load, []);

  useAlertsSocket((msg) => {
    if (msg.type === "incident_update") {
      load();
    } else if (msg.type === "alert_clip" && msg.incident_id !== null) {
      // The clip can still arrive for an alert just after it was promoted.
      setIncidents(
        (prev) =>
          prev?.map((i) =>
            i.id === msg.incident_id &&
            !i.clips.some((c) => c.id === msg.clip.id)
              ? { ...i, clips: [...i.clips, msg.clip] }
              : i,
          ) ?? prev,
      );
    }
  });

  const downloadReport = async (incident: Incident) => {
    setReportId(incident.id);
    try {
      const url = URL.createObjectURL(await incidentsApi.report(incident.id));
      const link = document.createElement("a");
      link.href = url;
      link.download = `incident-${incident.id}.pdf`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (err) {
      toast.error(
        "Couldn't make the report",
        err instanceof ApiError ? err.message : undefined,
      );
    } finally {
      setReportId(null);
    }
  };

  const act = async (incident: Incident, action: "acknowledge" | "resolve") => {
    setBusyId(incident.id);
    try {
      const updated =
        action === "acknowledge"
          ? await incidentsApi.acknowledge(incident.id)
          : await incidentsApi.resolve(incident.id);
      setIncidents(
        (prev) => prev?.map((i) => (i.id === updated.id ? updated : i)) ?? prev,
      );
      toast.success(
        action === "acknowledge"
          ? `Incident #${updated.id} acknowledged`
          : `Incident #${updated.id} resolved`,
      );
    } catch (err) {
      toast.error(
        action === "acknowledge"
          ? "Couldn't acknowledge incident"
          : "Couldn't resolve incident",
        err instanceof ApiError ? err.message : undefined,
      );
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <PageMeta
        title="Incidents | UniVerse"
        description="Human-reviewed security incidents"
      />
      <PageBreadcrumb pageTitle="Incidents" />

      <ComponentCard
        title="Incidents"
        description="Alerts a human has reviewed and confirmed. Acknowledge, then resolve once handled."
      >
        {error && (
          <div className="mb-4 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-600 dark:bg-red-500/10 dark:text-red-400">
            {error}
          </div>
        )}

        {incidents === null ? (
          <div className="flex justify-center py-12">
            <Spinner className="size-6" />
          </div>
        ) : incidents.length === 0 ? (
          <p className="py-12 text-center text-sm text-gray-500 dark:text-gray-400">
            No incidents yet. Promote an alert from the Alerts page to create
            one.
          </p>
        ) : (
          <div className="overflow-hidden rounded-xl border border-gray-200 dark:border-white/5">
            <div className="max-w-full overflow-x-auto">
              <Table>
                <TableHeader className="border-b border-gray-100 dark:border-white/5">
                  <TableRow>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Title
                    </TableCell>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Camera
                    </TableCell>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Priority
                    </TableCell>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Status
                    </TableCell>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Evidence
                    </TableCell>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Created
                    </TableCell>
                    <TableCell
                      isHeader
                      className="px-5 py-3 text-start text-xs font-medium text-gray-500 dark:text-gray-400"
                    >
                      Action
                    </TableCell>
                  </TableRow>
                </TableHeader>
                <TableBody className="divide-y divide-gray-100 dark:divide-white/5">
                  {incidents.map((incident) => (
                    <TableRow
                      key={incident.id}
                      id={`incident-${incident.id}`}
                      className={
                        highlight === incident.id ? HIGHLIGHT_ROW : undefined
                      }
                    >
                      <TableCell className="px-5 py-4 text-sm font-medium text-gray-800 dark:text-white/90">
                        {incident.title}
                      </TableCell>
                      <TableCell className="px-5 py-4 text-sm text-gray-500 dark:text-gray-400">
                        #{incident.camera_id}
                      </TableCell>
                      <TableCell className="px-5 py-4 text-sm text-gray-500 dark:text-gray-400">
                        {incident.priority}
                      </TableCell>
                      <TableCell className="px-5 py-4">
                        <StatusBadge status={incident.status} />
                      </TableCell>
                      <TableCell className="px-5 py-4">
                        <Evidence
                          clips={incident.clips}
                          images={incident.images}
                          title={`Incident #${incident.id} · ${incident.title}`}
                        />
                      </TableCell>
                      <TableCell className="px-5 py-4 text-sm text-gray-500 dark:text-gray-400">
                        {new Date(incident.created_at).toLocaleString()}
                      </TableCell>
                      <TableCell className="px-5 py-4">
                        {incident.status === "open" && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busyId === incident.id}
                            onClick={() => act(incident, "acknowledge")}
                          >
                            {busyId === incident.id ? (
                              <Spinner />
                            ) : (
                              "Acknowledge"
                            )}
                          </Button>
                        )}
                        {incident.status === "acknowledged" && (
                          <Button
                            size="sm"
                            disabled={busyId === incident.id}
                            onClick={() => act(incident, "resolve")}
                          >
                            {busyId === incident.id ? <Spinner /> : "Resolve"}
                          </Button>
                        )}
                        {incident.status === "resolved" && (
                          <span className="text-sm text-gray-400">Done</span>
                        )}
                        <Button
                          size="sm"
                          variant="outline"
                          className="ms-2"
                          disabled={reportId === incident.id}
                          onClick={() => void downloadReport(incident)}
                          aria-label={`Download PDF report of incident ${incident.id}`}
                        >
                          {reportId === incident.id ? <Spinner /> : "PDF"}
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </div>
        )}
      </ComponentCard>
    </div>
  );
}
