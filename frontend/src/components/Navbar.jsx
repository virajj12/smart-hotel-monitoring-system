import React, { useState, useEffect } from 'react';
import {
  ShieldCheck,
  BarChart3,
  Image as ImageIcon,
  Settings,
  Download,
  FileText,
  FolderArchive,
  Plus,
  Clock,
  Cloud,
  Menu,
} from 'lucide-react';
import { Button } from './ui/button';
import { Badge } from './ui/badge';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from './ui/dropdown-menu';

export default function Navbar({
  systemInfo,
  centralStatus,
  onOpenCentral,
  onOpenAddCamera,
  onOpenAnalytics,
  onOpenGallery,
  onOpenSettings,
  onExportCsv,
  onExportPdf,
  onExportBundle,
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
    <header className="sticky top-0 z-40 w-full border-b border-border bg-background/95 backdrop-blur-md px-3 sm:px-6 py-2.5 sm:py-3 transition-all">
      <div className="mx-auto flex max-w-[1680px] items-center justify-between gap-2 sm:gap-3">
        {/* Brand identity */}
        <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
          <div className="flex h-8 w-8 sm:h-9 sm:w-9 shrink-0 items-center justify-center rounded-md bg-muted border border-border text-foreground">
            <ShieldCheck className="h-4 w-4 sm:h-5 sm:w-5" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-sm font-semibold tracking-tight text-foreground truncate">
                Hotel Surveillance AI
              </span>
              <Badge variant="secondary" className="hidden sm:inline-flex shrink-0">
                AMFV 2.0
              </Badge>
            </div>
            <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5 truncate">
              <span className="flex items-center gap-1.5 font-medium tabular-nums shrink-0">
                <span className={`h-1.5 w-1.5 rounded-full ${onlineCams > 0 ? 'bg-emerald-500' : 'bg-rose-500'}`} />
                <span className="text-foreground">{onlineCams > 0 ? `${onlineCams}/${totalCams} Active` : 'No Feed'}</span>
              </span>
              <span className="hidden md:inline">&bull;</span>
              <span className="hidden md:inline truncate">
                {systemInfo?.device_label ? `${systemInfo.device_label}` : 'YOLOv8 + 10-Frame AMFV Consensus'}
              </span>
              {systemInfo?.cuda_warning && (
                <Badge
                  variant="outline"
                  className="hidden lg:inline-flex border-amber-500/40 text-amber-300 bg-amber-500/10 text-[10px] shrink-0"
                  title={systemInfo.cuda_warning}
                >
                  NVIDIA GPU Idle
                </Badge>
              )}
            </div>
          </div>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          {/* Clock Pill */}
          <div className="hidden xl:flex items-center gap-2 rounded-md border border-border bg-muted/50 px-3 py-1.5 text-xs tabular-nums text-muted-foreground">
            <Clock className="h-3.5 w-3.5" />
            <span>{timeStr || 'Connecting...'}</span>
          </div>

          <Button size="sm" onClick={onOpenAddCamera} className="px-2.5 sm:px-3">
            <Plus className="h-3.5 w-3.5" />
            <span className="hidden xs:inline">Add Camera</span>
          </Button>

          {/* Desktop Action Buttons */}
          <Button variant="outline" size="sm" onClick={onOpenAnalytics} className="hidden md:inline-flex">
            <BarChart3 className="h-3.5 w-3.5" />
            <span className="hidden lg:inline">Analytics</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onOpenGallery} className="hidden md:inline-flex">
            <ImageIcon className="h-3.5 w-3.5" />
            <span className="hidden lg:inline">Evidence</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onExportCsv} className="hidden md:inline-flex" title="Export CSV with Snapshot URLs">
            <Download className="h-3.5 w-3.5" />
            <span className="hidden lg:inline">CSV Audit</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onExportPdf} className="hidden md:inline-flex" title="Download PDF Compliance Report">
            <FileText className="h-3.5 w-3.5" />
            <span className="hidden lg:inline">PDF</span>
          </Button>

          <Button variant="outline" size="sm" onClick={onExportBundle} className="hidden xl:inline-flex" title="Download ZIP (CSV + Snapshot Images)">
            <FolderArchive className="h-3.5 w-3.5" />
            <span>Evidence ZIP</span>
          </Button>

          <Button
            variant="outline"
            size="sm"
            onClick={onOpenCentral}
            className="px-2.5 sm:px-3"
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

          <Button variant="ghost" size="icon" onClick={onOpenSettings} title="Surveillance Settings" className="hidden md:inline-flex">
            <Settings className="h-4 w-4" />
          </Button>

          {/* Mobile Menu (< md) */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="icon" className="md:hidden" title="More Actions">
                <Menu className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-48">
              <DropdownMenuItem onClick={onOpenAnalytics} className="gap-2">
                <BarChart3 className="h-4 w-4" />
                <span>Analytics</span>
              </DropdownMenuItem>
              <DropdownMenuItem onClick={onOpenGallery} className="gap-2">
                <ImageIcon className="h-4 w-4" />
                <span>Evidence Gallery</span>
              </DropdownMenuItem>
              <DropdownMenuItem onClick={onExportCsv} className="gap-2">
                <Download className="h-4 w-4" />
                <span>Export CSV Audit</span>
              </DropdownMenuItem>
              <DropdownMenuItem onClick={onExportPdf} className="gap-2">
                <FileText className="h-4 w-4" />
                <span>Download PDF Report</span>
              </DropdownMenuItem>
              <DropdownMenuItem onClick={onExportBundle} className="gap-2">
                <FolderArchive className="h-4 w-4" />
                <span>Export Evidence ZIP</span>
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={onOpenSettings} className="gap-2">
                <Settings className="h-4 w-4" />
                <span>Surveillance Settings</span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
  );
}
