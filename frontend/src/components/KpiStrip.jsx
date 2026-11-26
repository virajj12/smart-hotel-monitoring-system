import React from 'react';
import {
  AlertTriangle,
  Bug,
  UserX,
  ShieldCheck,
  Grid2X2,
  PanelRightClose,
  PanelRightOpen,
} from 'lucide-react';
import { Button } from './ui/button';

export default function KpiStrip({
  stats,
  amfvData,
  focusedCamId,
  onResetFocus,
  isInspectorOpen,
  onToggleInspector,
}) {
  const total = stats?.total ?? 0;
  const pest = stats?.pest ?? 0;
  const hygiene = stats?.hygiene ?? 0;
  const confirmedPests = amfvData?.confirmed || [];
  const hasActiveAlert = confirmedPests.length > 0;

  return (
    <div className="w-full flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 mb-3 rounded-lg border border-border bg-card">
      {/* Left: Compact Metric Pills */}
      <div className="flex items-center flex-wrap gap-2 text-xs">
        <div className="flex items-center gap-2 px-3 py-1 rounded-md bg-muted/50 border border-border">
          <AlertTriangle className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="text-muted-foreground font-medium">Total:</span>
          <span className="font-semibold tabular-nums text-foreground">{total}</span>
        </div>

        <div className={`flex items-center gap-2 px-3 py-1 rounded-md border ${
          pest > 0
            ? 'bg-rose-500/10 border-rose-500/30 text-rose-400'
            : 'bg-muted/50 border-border text-muted-foreground'
        }`}>
          <Bug className="h-3.5 w-3.5" />
          <span className="font-medium">Pests:</span>
          <span className={`font-semibold tabular-nums ${pest > 0 ? 'text-rose-400' : 'text-foreground'}`}>{pest}</span>
        </div>

        <div className={`flex items-center gap-2 px-3 py-1 rounded-md border ${
          hygiene > 0
            ? 'bg-amber-500/10 border-amber-500/30 text-amber-300'
            : 'bg-muted/50 border-border text-muted-foreground'
        }`}>
          <UserX className="h-3.5 w-3.5" />
          <span className="font-medium">Hygiene:</span>
          <span className={`font-semibold tabular-nums ${hygiene > 0 ? 'text-amber-300' : 'text-foreground'}`}>{hygiene}</span>
        </div>

        <div className="hidden sm:flex items-center gap-2 px-3 py-1 rounded-md bg-muted/50 border border-border text-muted-foreground">
          <ShieldCheck className={`h-3.5 w-3.5 ${hasActiveAlert ? 'text-rose-400' : 'text-emerald-500'}`} />
          <span className="font-medium">Consensus:</span>
          <span className={`font-medium ${hasActiveAlert ? 'text-rose-400' : 'text-foreground'}`}>
            {hasActiveAlert ? 'Breach Detected' : 'Normal'}
          </span>
        </div>
      </div>

      {/* Right: Layout Switchers & Inspector Toggle */}
      <div className="flex items-center gap-2">
        {focusedCamId && (
          <Button variant="outline" size="sm" onClick={onResetFocus} className="h-7 px-2.5 text-xs">
            <Grid2X2 className="h-3.5 w-3.5" />
            <span>Restore Grid</span>
          </Button>
        )}

        <Button
          variant="outline"
          size="sm"
          onClick={onToggleInspector}
          className="h-7 px-2.5 text-xs"
          title={isInspectorOpen ? 'Collapse Inspector for Full-Width Video' : 'Expand Inspector Panel'}
        >
          {isInspectorOpen ? (
            <>
              <PanelRightClose className="h-3.5 w-3.5" />
              <span className="hidden md:inline">Collapse Panel</span>
            </>
          ) : (
            <>
              <PanelRightOpen className="h-3.5 w-3.5" />
              <span>Show Panel</span>
            </>
          )}
        </Button>
      </div>
    </div>
  );
}
