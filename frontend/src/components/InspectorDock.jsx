import React, { useState } from 'react';
import { 
  FileText, 
  ShieldAlert, 
  Camera, 
  FileSpreadsheet, 
  Trash2, 
  ShieldCheck, 
  Plus, 
  Activity, 
  ExternalLink,
  FolderArchive
} from 'lucide-react';
import { Card } from './ui/card';
import { Button } from './ui/button';
import { Badge } from './ui/badge';
import { Progress } from './ui/progress';
import { Tabs, TabsList, TabsTrigger } from './ui/tabs';

const LABEL_MAP = {
  cockroach: '🪳 Cockroach Incursion',
  lizard: '🦎 Lizard Detected',
  rat: '🐀 Rat Sighting',
  no_apron: '🧥 Missing Apron',
  no_gloves: '🧤 Missing Gloves',
  no_hairnet: '👒 Missing Hairnet',
};

const PESTS = ['cockroach', 'lizard', 'rat'];

const VIOLATIONS_CONFIG = {
  pests: [
    { id: 'cockroach', label: 'Cockroach', icon: '🪳' },
    { id: 'lizard', label: 'Lizard', icon: '🦎' },
    { id: 'rat', label: 'Rat', icon: '🐀' },
  ],
  hygiene: [
    { id: 'no_apron', label: 'No Apron', icon: '🧥' },
    { id: 'no_gloves', label: 'No Gloves', icon: '🧤' },
    { id: 'no_hairnet', label: 'No Hairnet', icon: '👒' },
  ],
};

export default function InspectorDock({
  logs = [],
  amfvData = {},
  cameras = [],
  selectedCameraId,
  onSelectCamera,
  onClearLogs,
  onExportCsv,
  onExportPdf,
  onExportBundle,
  onViewSnapshot,
  onOpenAddCamera,
}) {
  const [activeTab, setActiveTab] = useState('logs');
  const [logFilter, setLogFilter] = useState('all');

  // Filter logs
  const filteredLogs = logs.filter((log) => {
    const isPest = PESTS.includes(log.class || log.label);
    if (logFilter === 'pests') return isPest;
    if (logFilter === 'hygiene') return !isPest;
    return true;
  });

  // AMFV computations
  const windowSize = amfvData?.window_size ?? 10;
  const ratios = amfvData?.ratios || {};
  const confirmedList = amfvData?.confirmed || [];
  const thresholds = amfvData?.thresholds || {};

  const renderAmfvRow = (item) => {
    const ratio = ratios[item.id] ?? 0;
    const threshold = thresholds[item.id] ?? (item.id.includes('no_') ? 0.40 : 0.20);
    const isConfirmed = confirmedList.includes(item.id);

    const pct = Math.min(100, Math.round(ratio * 100));
    const thrPct = Math.round(threshold * 100);

    let indicatorColor = "bg-zinc-500";
    if (isConfirmed) {
      indicatorColor = "bg-rose-500 shadow-[0_0_8px_rgba(239,68,68,0.5)]";
    } else if (pct >= thrPct * 0.7) {
      indicatorColor = "bg-amber-400";
    }

    return (
      <div key={item.id} className="space-y-1.5 p-2.5 rounded-md bg-muted/40 border border-border mb-2">
        <div className="flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 font-medium">
            <span className="text-sm">{item.icon}</span>
            <span className={isConfirmed ? 'text-rose-400 font-semibold' : 'text-foreground'}>
              {item.label}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <span className={`tabular-nums text-xs ${isConfirmed ? 'text-rose-400 font-semibold' : 'text-muted-foreground'}`}>
              {pct}% <span className="text-muted-foreground/50">/</span> {thrPct}%
            </span>
            {isConfirmed && (
              <Badge variant="destructive" className="h-4 px-1.5 py-0 text-[10px] font-semibold uppercase animate-pulse">
                Alert
              </Badge>
            )}
          </div>
        </div>

        <div className="relative pt-0.5">
          <Progress value={pct} indicatorClassName={indicatorColor} className="h-1.5 bg-muted" />
          <div
            className="absolute top-0.5 bottom-0 w-0.5 bg-white/60 z-10"
            style={{ left: `${thrPct}%` }}
            title={`Threshold: ${thrPct}%`}
          />
        </div>
      </div>
    );
  };

  return (
    <Card className="flex flex-col h-[460px] lg:h-[calc(100vh-140px)] lg:min-h-[500px] overflow-hidden">
      {/* ── TOP TAB NAVIGATION (shadcn Tabs) ──────────────────────────── */}
      <div className="p-2 border-b border-border bg-muted/30 shrink-0">
        <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
          <TabsList className="grid w-full grid-cols-3">
            <TabsTrigger value="logs" className="gap-1.5">
              <FileText className="h-3.5 w-3.5" />
              <span>Logs</span>
              {logs.length > 0 && (
                <span className="text-[11px] tabular-nums text-muted-foreground">({logs.length})</span>
              )}
            </TabsTrigger>
            <TabsTrigger value="amfv" className="gap-1.5">
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>AMFV</span>
              {confirmedList.length > 0 && (
                <span className="h-1.5 w-1.5 rounded-full bg-rose-500 animate-pulse" />
              )}
            </TabsTrigger>
            <TabsTrigger value="cameras" className="gap-1.5">
              <Camera className="h-3.5 w-3.5" />
              <span>Feeds</span>
              <span className="text-[11px] tabular-nums text-muted-foreground">({cameras.length})</span>
            </TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      {/* ── TAB 1: INCIDENT LOGS ─────────────────────────────────────────── */}
      {activeTab === 'logs' && (
        <div className="flex-1 flex flex-col p-3 min-h-0 overflow-hidden">
          {/* Controls Bar */}
          <div className="flex items-center justify-between pb-2 mb-2 border-b border-border shrink-0">
            {/* Filter Tabs */}
            <Tabs value={logFilter} onValueChange={setLogFilter}>
              <TabsList className="h-7 p-0.5">
                {['all', 'pests', 'hygiene'].map((f) => (
                  <TabsTrigger key={f} value={f} className="h-6 px-2 text-xs">
                    {f.charAt(0).toUpperCase() + f.slice(1)}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>

            {/* Actions */}
            <div className="flex items-center gap-1.5">
              <Button
                variant="outline"
                size="sm"
                onClick={onExportCsv}
                className="h-7 px-2 text-xs gap-1"
                title="Download CSV report with Snapshot URLs"
              >
                <FileSpreadsheet className="h-3 w-3" />
                <span>CSV</span>
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={onExportPdf}
                className="h-7 px-2 text-xs gap-1"
                title="Download PDF compliance report"
              >
                <FileText className="h-3 w-3" />
                <span>PDF</span>
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={onExportBundle}
                className="h-7 px-2 text-xs gap-1"
                title="Download ZIP with CSV + Snapshot Images"
              >
                <FolderArchive className="h-3 w-3" />
                <span>ZIP</span>
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={onClearLogs}
                className="h-7 px-2 text-xs text-rose-400 hover:text-rose-300 gap-1"
                title="Clear Logs"
              >
                <Trash2 className="h-3 w-3" />
                <span>Clear</span>
              </Button>
            </div>
          </div>

          {/* Scrollable Log Entries */}
          <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
            {filteredLogs.length === 0 ? (
              <div className="flex flex-col items-center justify-center h-full text-center text-muted-foreground py-12">
                <ShieldCheck className="h-9 w-9 mb-2 opacity-50" />
                <div className="text-xs font-semibold text-foreground">No Incidents Recorded</div>
                <div className="text-xs text-muted-foreground max-w-[220px] mt-1">
                  Surveillance stream is active. AMFV consensus verifying all frames.
                </div>
              </div>
            ) : (
              filteredLogs.map((log, idx) => {
                const rawLabel = log.class || log.label || 'violation';
                const isPest = PESTS.includes(rawLabel);
                const title = LABEL_MAP[rawLabel] || rawLabel;
                const camName = log.camera_name || log.camera_id || 'Kitchen';
                const rawSnap = log.snapshot || log.snapshot_path;
                let snapshotUrl = null;
                if (rawSnap) {
                  const normSnap = String(rawSnap).replace(/\\/g, '/');
                  if (normSnap.startsWith('/')) {
                    snapshotUrl = normSnap;
                  } else if (normSnap.startsWith('snapshots/')) {
                    snapshotUrl = `/${normSnap}`;
                  } else {
                    snapshotUrl = `/snapshots/${normSnap}`;
                  }
                }

                return (
                  <div
                    key={log.id || `${log.timestamp}-${idx}`}
                    className="flex items-center gap-2.5 p-2.5 rounded-md border border-border bg-muted/30 hover:bg-muted/60 transition-colors"
                  >
                    <span className={`h-2 w-2 rounded-full shrink-0 ${isPest ? 'bg-rose-500' : 'bg-amber-400'}`} />

                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="text-xs font-medium text-foreground truncate">
                          {title}
                        </span>
                        {(log.amfv_verified || log.verified) && (
                          <Badge variant="outline" className="h-4 px-1.5 py-0 text-[10px]">
                            Verified
                          </Badge>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 text-xs text-muted-foreground mt-0.5 tabular-nums">
                        <span className="truncate max-w-[90px]">{camName}</span>
                        <span>&bull;</span>
                        <span>{log.timestamp ? new Date(log.timestamp).toLocaleTimeString() : 'Recent'}</span>
                        {log.confidence > 0 && (
                          <>
                            <span>&bull;</span>
                            <span className="text-foreground font-medium">{Math.round(log.confidence * 100)}%</span>
                          </>
                        )}
                      </div>
                    </div>

                    {snapshotUrl && (
                      <div
                        className="h-8 w-11 rounded overflow-hidden border border-border cursor-pointer shrink-0 hover:opacity-80 transition-opacity"
                        onClick={() => onViewSnapshot(snapshotUrl)}
                        title="Click to view evidence snapshot"
                      >
                        <img
                          src={snapshotUrl}
                          alt="Violation Evidence"
                          className="h-full w-full object-cover"
                          onError={(e) => { e.currentTarget.style.display = 'none'; }}
                        />
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* ── TAB 2: AMFV TELEMETRY ───────────────────────────────────────── */}
      {activeTab === 'amfv' && (
        <div className="flex-1 flex flex-col p-3 min-h-0 overflow-y-auto">
          <div className="flex items-center justify-between pb-2.5 mb-3 border-b border-border shrink-0">
            <div>
              <div className="text-xs font-semibold text-foreground">Temporal Frame Voting</div>
              <div className="text-xs text-muted-foreground">Rolling consensus: {windowSize} frames</div>
            </div>
            <Badge variant="outline">Active</Badge>
          </div>

          <div className="space-y-4">
            <div>
              <div className="text-xs font-medium text-muted-foreground mb-2">
                Pest Incursion Thresholds
              </div>
              {VIOLATIONS_CONFIG.pests.map(renderAmfvRow)}
            </div>

            <div>
              <div className="text-xs font-medium text-muted-foreground mb-2">
                Hygiene Compliance Thresholds
              </div>
              {VIOLATIONS_CONFIG.hygiene.map(renderAmfvRow)}
            </div>
          </div>
        </div>
      )}

      {/* ── TAB 3: CAMERA FEEDS MANAGER ─────────────────────────────────── */}
      {activeTab === 'cameras' && (
        <div className="flex-1 flex flex-col p-3 min-h-0 overflow-y-auto">
          <div className="flex items-center justify-between pb-2.5 mb-3 border-b border-border shrink-0">
            <div>
              <div className="text-xs font-semibold text-foreground">Surveillance Feeds</div>
              <div className="text-xs text-muted-foreground">{cameras.length} camera stream{cameras.length === 1 ? '' : 's'}</div>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenAddCamera}
              className="h-7 px-2.5 text-xs gap-1"
            >
              <Plus className="h-3 w-3" />
              <span>Add Stream</span>
            </Button>
          </div>

          <div className="space-y-2">
            <div
              onClick={() => onSelectCamera(null)}
              className={`flex items-center justify-between p-2.5 rounded-md border cursor-pointer transition-colors ${
                selectedCameraId === null
                  ? 'border-foreground bg-accent text-foreground'
                  : 'border-border bg-muted/30 text-muted-foreground hover:bg-muted/60'
              }`}
            >
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span className="text-xs font-medium text-foreground">All Cameras (Merged)</span>
              </div>
              <span className="text-xs text-muted-foreground">Default</span>
            </div>

            {cameras.map((cam) => {
              const isSelected = selectedCameraId === cam.id;
              const isOnline = cam.connected ?? (cam.status === 'online');

              return (
                <div
                  key={cam.id}
                  onClick={() => onSelectCamera(cam.id)}
                  className={`flex items-center justify-between p-2.5 rounded-md border cursor-pointer transition-colors ${
                    isSelected
                      ? 'border-foreground bg-accent text-foreground'
                      : 'border-border bg-muted/30 text-muted-foreground hover:bg-muted/60'
                  }`}
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className={`h-2 w-2 rounded-full ${isOnline ? 'bg-emerald-500' : 'bg-muted-foreground'}`} />
                      <span className="text-xs font-medium text-foreground">{cam.name}</span>
                    </div>
                    <div className="text-xs text-muted-foreground mt-0.5">
                      {cam.location || 'Kitchen'} &bull; {cam.source_type?.toUpperCase() || 'RTSP'}
                    </div>
                  </div>

                  <div className="text-right">
                    <Badge variant="outline">
                      {isOnline ? 'Online' : 'Offline'}
                    </Badge>
                    {cam.fps != null && (
                      <div className="text-xs tabular-nums text-muted-foreground mt-0.5">{cam.fps} FPS</div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </Card>
  );
}
