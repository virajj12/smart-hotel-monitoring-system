import React from 'react';
import {
  Maximize2,
  Minimize2,
  MoreVertical,
  Play,
  Plus,
  Trash2,
  Filter,
  FlipHorizontal2,
  Camera,
  Activity,
} from 'lucide-react';
import { Card, CardTitle, CardDescription } from './ui/card';
import { Button } from './ui/button';
import { Badge } from './ui/badge';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from './ui/dropdown-menu';

export default function CameraGrid({
  cameras = [],
  focusedCamId,
  onToggleFocus,
  onSelectCamera,
  onToggleMirror,
  onRemoveCamera,
  onOpenAddCamera,
  onAddDemoCamera,
}) {
  if (cameras.length === 0) {
    return (
      <Card className="flex flex-col items-center justify-center p-6 sm:p-12 text-center h-full min-h-[340px] sm:min-h-[480px] border-dashed">
        <div className="flex h-12 w-12 items-center justify-center rounded-lg bg-muted text-muted-foreground border border-border mb-3">
          <Camera className="h-6 w-6" />
        </div>
        <CardTitle className="text-base mb-1">No CCTV Stream Connected</CardTitle>
        <CardDescription className="max-w-md mb-5">
          Connect your hotel kitchen IP/RTSP camera, mobile webcam, or load the demo surveillance video to begin real-time AI monitoring.
        </CardDescription>
        <div className="flex flex-wrap justify-center gap-2.5">
          <Button onClick={onOpenAddCamera}>
            <Plus className="h-4 w-4" />
            <span>Connect Camera</span>
          </Button>
          <Button variant="outline" onClick={onAddDemoCamera}>
            <Play className="h-4 w-4" />
            <span>Load Demo Video</span>
          </Button>
        </div>
      </Card>
    );
  }

  const isSingle = cameras.length === 1 || focusedCamId != null;

  return (
    <div
      className={`grid gap-4 w-full ${
        isSingle
          ? 'grid-cols-1'
          : 'grid-cols-1 md:grid-cols-2'
      }`}
    >
      {cameras.map((cam) => {
        const isFocused = focusedCamId === cam.id;
        const isOnline = cam.connected ?? (cam.status === 'online');

        if (focusedCamId && !isFocused) return null;

        return (
          <Card key={cam.id} className="overflow-hidden flex flex-col p-0">
            {/* Camera Header Bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 p-3 sm:p-3.5 border-b border-border bg-muted/30">
              <div className="flex items-center gap-2.5 min-w-0">
                <Camera className="h-4 w-4 text-muted-foreground shrink-0" />
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-foreground leading-tight truncate">{cam.name}</div>
                  <div className="text-xs text-muted-foreground truncate">{cam.location || 'Kitchen'} &bull; {cam.source_type?.toUpperCase() || 'FILE'}</div>
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                <Badge variant="outline">
                  <span className={`h-1.5 w-1.5 rounded-full ${isOnline ? 'bg-emerald-500' : 'bg-muted-foreground'}`} />
                  <span>{isOnline ? 'Live' : 'Offline'}</span>
                </Badge>
                {cam.fps != null && (
                  <Badge variant="secondary" className="tabular-nums">
                    {cam.fps} FPS
                  </Badge>
                )}
              </div>
            </div>

            {/* Video Feed Stage */}
            <div className={`relative w-full bg-black flex items-center justify-center overflow-hidden ${
              isSingle ? 'aspect-video lg:max-h-[calc(100vh-250px)]' : 'aspect-video'
            }`}>
              <img
                src={`/video_feed/${cam.id}`}
                alt={cam.name}
                className="w-full h-full object-contain block"
                onError={(e) => {
                  if (!e.currentTarget.dataset.retried) {
                    e.currentTarget.dataset.retried = 'true';
                    e.currentTarget.src = '/video_feed';
                  }
                }}
              />

              {/* Video Overlay Badges (Top-Left) */}
              <div className="absolute top-3 left-3 flex items-center gap-1.5 z-10">
                <Badge variant="destructive" className="bg-rose-600/90 text-white border-0 backdrop-blur-sm">
                  <span className="h-1.5 w-1.5 rounded-full bg-white animate-pulse" />
                  <span>REC</span>
                </Badge>
                <Badge variant="outline" className="bg-black/75 border-border/60 text-foreground backdrop-blur-sm">
                  YOLOv8 &bull; 45%
                </Badge>
              </div>

              {/* Reconnection Overlay */}
              {!isOnline && (
                <div className="absolute inset-0 bg-black/90 flex flex-col items-center justify-center z-20">
                  <Activity className="h-7 w-7 text-muted-foreground animate-spin mb-2" />
                  <span className="text-xs text-muted-foreground">Reconnecting surveillance stream...</span>
                </div>
              )}
            </div>

            {/* Camera Footer Controls */}
            <div className="flex items-center justify-between p-3 border-t border-border bg-muted/20">
              <span className="text-xs text-muted-foreground">
                Violations Logged: <strong className="text-foreground font-semibold tabular-nums">{cam.violation_count || 0}</strong>
              </span>

              <div className="flex items-center gap-1.5">
                <Button
                  variant="outline"
                  size="sm"
                  className="h-7 px-2.5 text-xs"
                  onClick={() => onToggleFocus(cam.id)}
                  title={isFocused ? 'Restore Grid View' : 'Maximize this Camera'}
                >
                  {isFocused ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
                  <span>{isFocused ? 'Restore' : 'Focus'}</span>
                </Button>

                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="ghost" size="icon" className="h-7 w-7">
                      <MoreVertical className="h-3.5 w-3.5" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem onClick={() => onSelectCamera(cam.id)} className="gap-2 text-xs">
                      <Filter className="h-3.5 w-3.5" />
                      <span>Filter Stats by this Camera</span>
                    </DropdownMenuItem>
                    {onToggleMirror && (
                      <DropdownMenuItem onClick={() => onToggleMirror(cam)} className="gap-2 text-xs">
                        <FlipHorizontal2 className="h-3.5 w-3.5" />
                        <span>{cam.mirror ? 'Disable Horizontal Flip' : 'Flip Horizontal (Un-mirror)'}</span>
                      </DropdownMenuItem>
                    )}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      onClick={() => onRemoveCamera(cam.id)}
                      className="gap-2 text-xs text-rose-400 focus:bg-rose-500/10 focus:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      <span>Remove Camera</span>
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
          </Card>
        );
      })}
    </div>
  );
}
