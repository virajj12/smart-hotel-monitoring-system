import React, { useState, useEffect } from 'react';
import { 
  ShieldCheck, 
  BarChart3, 
  Image as ImageIcon, 
  Settings, 
  Download, 
  Plus, 
  Clock,
  Cloud,
} from 'lucide-react';
import { Button } from './ui/button';
import { Badge } from './ui/badge';

export default function Navbar({
  systemInfo,
  centralStatus,
  onOpenCentral,
  onOpenAddCamera,
  onOpenAnalytics,
  onOpenGallery,
  onOpenSettings,
  onExportCsv,
}) {
  const [timeStr, setTimeStr] = useState('');

  useEffect(() => {
    const updateTime = () => {
      const now = new Date();
      setTimeStr(
        now.toLocaleDateString('en-US', {
          weekday: 'short',
          month: 'short',
          day: 'numeric',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
        })
      );
    };
    updateTime();
    const interval = setInterval(updateTime, 1000);
    return () => clearInterval(interval);
  }, []);

  const onlineCams = systemInfo?.online_cameras ?? 0;
  const totalCams = systemInfo?.total_cameras ?? 0;

  return (
    <header className="sticky top-0 z-40 w-full border-b border-border bg-background/90 backdrop-blur-md px-6 py-3 transition-all">
      <div className="mx-auto flex max-w-[1680px] items-center justify-between">
        {/* Brand identity */}
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-md bg-muted border border-border text-foreground">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight text-foreground">
                Hotel Surveillance AI
              </span>
              <Badge variant="secondary">
                AMFV 2.0
              </Badge>
            </div>
            <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5">
              <span className="flex items-center gap-1.5 font-medium tabular-nums">
                <span className={`h-1.5 w-1.5 rounded-full ${onlineCams > 0 ? 'bg-emerald-500' : 'bg-rose-500'}`} />
                <span className="text-foreground">{onlineCams > 0 ? `${onlineCams}/${totalCams} Active Feeds` : 'No Active Feed'}</span>
              </span>
              <span>&bull;</span>
              <span>YOLOv8 + 10-Frame AMFV Consensus</span>
            </div>
          </div>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2">
          {/* Clock Pill */}
          <div className="hidden md:flex items-center gap-2 rounded-md border border-border bg-muted/50 px-3 py-1.5 text-xs tabular-nums text-muted-foreground">
            <Clock className="h-3.5 w-3.5" />
            <span>{timeStr || 'Connecting...'}</span>
          </div>

          <Button size="sm" onClick={onOpenAddCamera}>
            <Plus className="h-3.5 w-3.5" />
            <span>Add Camera</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onOpenAnalytics}>
            <BarChart3 className="h-3.5 w-3.5" />
            <span>Analytics</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onOpenGallery}>
            <ImageIcon className="h-3.5 w-3.5" />
            <span>Evidence</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onExportCsv}>
            <Download className="h-3.5 w-3.5" />
            <span>CSV Audit</span>
          </Button>

          <Button
            variant="outline"
            size="sm"
            onClick={onOpenCentral}
            title={
              centralStatus?.connected
                ? 'Central fleet: connected'
                : centralStatus?.configured
                  ? 'Central fleet: offline'
                  : 'Connect to central fleet'
            }
          >
            <Cloud className="h-3.5 w-3.5" />
            <span className="hidden lg:inline">Central</span>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                centralStatus?.connected
                  ? 'bg-emerald-500'
                  : centralStatus?.configured
                    ? 'bg-amber-400'
                    : 'bg-muted-foreground'
              }`}
            />
            {centralStatus?.unsynced_count > 0 && (
              <Badge variant="warning" className="h-4 px-1 text-[10px] tabular-nums">
                {centralStatus.unsynced_count}
              </Badge>
            )}
          </Button>

          <Button variant="ghost" size="icon" onClick={onOpenSettings} title="Surveillance Settings">
            <Settings className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </header>
  );
}
