import React, { useState, useEffect, useCallback } from 'react';
import Navbar from './components/Navbar';
import KpiStrip from './components/KpiStrip';
import CameraGrid from './components/CameraGrid';
import InspectorDock from './components/InspectorDock';

import AddCameraModal from './components/AddCameraModal';
import AnalyticsModal from './components/AnalyticsModal';
import SnapshotGalleryModal from './components/SnapshotGalleryModal';
import SettingsModal from './components/SettingsModal';
import CentralConnectModal from './components/CentralConnectModal';

import { api } from './services/api';
import { Badge } from './components/ui/badge';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from './components/ui/dialog';
import { toast } from './components/ui/sonner';

export default function App() {
  // Telemetry & Data State
  const [cameras, setCameras] = useState([]);
  const [selectedCameraId, setSelectedCameraId] = useState(null);
  const [focusedCamId, setFocusedCamId] = useState(null);
  const [stats, setStats] = useState({ total: 0, pest: 0, hygiene: 0, breakdown: {} });
  const [logs, setLogs] = useState([]);
  const [amfvData, setAmfvData] = useState({});
  const [systemInfo, setSystemInfo] = useState(null);

  // Inspector Panel Collapse State (True by default)
  const [isInspectorOpen, setIsInspectorOpen] = useState(true);

  // Modal Visibility State
  const [isAddCameraOpen, setIsAddCameraOpen] = useState(false);
  const [isAnalyticsOpen, setIsAnalyticsOpen] = useState(false);
  const [isGalleryOpen, setIsGalleryOpen] = useState(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isCentralOpen, setIsCentralOpen] = useState(false);
  const [centralStatus, setCentralStatus] = useState(null);
  const [zoomedImageUrl, setZoomedImageUrl] = useState(null);

  // Fetch cameras
  const fetchCameras = useCallback(async () => {
    try {
      const data = await api.getCameras();
      setCameras(data || []);
    } catch (err) {
      console.error('Failed to load cameras', err);
    }
  }, []);

  // Fetch telemetry data
  const fetchTelemetry = useCallback(async () => {
    try {
      const [logsRes, amfvRes, statsRes, sysRes] = await Promise.allSettled([
        api.getLogs(selectedCameraId),
        api.getAmfvStatus(selectedCameraId),
        api.getStats(selectedCameraId),
        api.getSystemInfo(),
      ]);

      if (logsRes.status === 'fulfilled') setLogs(logsRes.value || []);
      if (amfvRes.status === 'fulfilled') setAmfvData(amfvRes.value || {});
      if (statsRes.status === 'fulfilled') setStats(statsRes.value || { total: 0, pest: 0, hygiene: 0, breakdown: {} });
      if (sysRes.status === 'fulfilled') setSystemInfo(sysRes.value || null);
    } catch (err) {
      console.error('Polling error', err);
    }
  }, [selectedCameraId]);

  const fetchCentralStatus = useCallback(async () => {
    try {
      const data = await api.getCentralStatus();
      setCentralStatus(data || null);
    } catch (err) {
      console.error('Failed to load central connection status', err);
    }
  }, []);

  // Initial load & Polling
  useEffect(() => {
    fetchCameras();
    fetchTelemetry();
    fetchCentralStatus();

    const telemetryInterval = setInterval(fetchTelemetry, 2200);
    const cameraInterval = setInterval(fetchCameras, 6000);
    const centralInterval = setInterval(fetchCentralStatus, 5000);

    return () => {
      clearInterval(telemetryInterval);
      clearInterval(cameraInterval);
      clearInterval(centralInterval);
    };
  }, [fetchCameras, fetchTelemetry, fetchCentralStatus]);

  // Actions
  const handleAddDemoCamera = async () => {
    try {
      await api.addCamera({
        name: 'Kitchen CCTV Feed (demo1)',
        location: 'Kitchen - Surveillance Area',
        source_type: 'file',
        file_path: 'demo1.mp4',
      });
      await fetchCameras();
      await fetchTelemetry();
      toast.success('Kitchen CCTV demo stream loaded');
    } catch (err) {
      toast.error(`Failed to load demo video: ${err.message}`);
    }
  };

  const handleRemoveCamera = async (id) => {
    if (!window.confirm('Remove this CCTV camera stream?')) return;
    try {
      await api.deleteCamera(id);
      if (selectedCameraId === id) setSelectedCameraId(null);
      if (focusedCamId === id) setFocusedCamId(null);
      fetchCameras();
      fetchTelemetry();
      toast.success('Camera stream removed successfully');
    } catch (err) {
      toast.error(`Failed to remove camera: ${err.message}`);
    }
  };

  const handleToggleMirror = async (cam) => {
    const nextMirror = !cam.mirror;
    try {
      await api.updateCamera(cam.id, { mirror: nextMirror });
      await fetchCameras();
      toast.success(
        nextMirror
          ? `Horizontal flip enabled for "${cam.name}"`
          : `Standard orientation restored for "${cam.name}"`
      );
    } catch (err) {
      toast.error(`Failed to update camera orientation: ${err.message}`);
    }
  };

  const handleClearLogs = async () => {
    if (!window.confirm('Clear all incident logs for the selected view?')) return;
    try {
      await api.clearLogs(selectedCameraId);
      fetchTelemetry();
      toast.success('Incident logs cleared');
    } catch (err) {
      toast.error(`Failed to clear logs: ${err.message}`);
    }
  };

  const handleExportCsv = () => {
    window.open(api.getCsvExportUrl(selectedCameraId), '_blank');
    toast.info('Downloading incident audit CSV...');
  };

  const handleExportPdf = () => {
    window.open(api.getPdfExportUrl(selectedCameraId), '_blank');
    toast.info('Generating PDF audit report...');
  };

  const handleExportBundle = () => {
    window.open(api.getBundleExportUrl(selectedCameraId), '_blank');
    toast.info('Packaging CSV + snapshot images (.zip)...');
  };

  return (
    <div className="flex flex-col min-h-screen bg-background text-foreground">
      {/* Top Navigation Bar */}
      <Navbar
        systemInfo={systemInfo}
        centralStatus={centralStatus}
        onOpenCentral={() => setIsCentralOpen(true)}
        onOpenAddCamera={() => setIsAddCameraOpen(true)}
        onOpenAnalytics={() => setIsAnalyticsOpen(true)}
        onOpenGallery={() => setIsGalleryOpen(true)}
        onOpenSettings={() => setIsSettingsOpen(true)}
        onExportCsv={handleExportCsv}
        onExportPdf={handleExportPdf}
        onExportBundle={handleExportBundle}
      />

      {/* Main Surveillance Workspace */}
      <main className="flex-1 max-w-[1740px] w-full mx-auto p-3 sm:p-4 flex flex-col">
        {/* Slim KPI Strip (Replaces bulky 3-column cards) */}
        <KpiStrip
          stats={stats}
          amfvData={amfvData}
          focusedCamId={focusedCamId}
          onResetFocus={() => setFocusedCamId(null)}
          isInspectorOpen={isInspectorOpen}
          onToggleInspector={() => setIsInspectorOpen((prev) => !prev)}
        />

        {/* Dynamic Canvas: CCTV Stream Stage (Left) & Unified Inspector Dock (Right) */}
        <div className={`grid gap-4 items-start transition-all ${
          isInspectorOpen
            ? 'grid-cols-1 lg:grid-cols-[minmax(0,1fr)_370px]'
            : 'grid-cols-1'
        }`}>
          {/* Hero Video Canvas */}
          <section className="flex flex-col w-full min-w-0">
            <CameraGrid
              cameras={cameras}
              focusedCamId={focusedCamId}
              onToggleFocus={(id) => setFocusedCamId(focusedCamId === id ? null : id)}
              onSelectCamera={(id) => setSelectedCameraId(id)}
              onToggleMirror={handleToggleMirror}
              onRemoveCamera={handleRemoveCamera}
              onOpenAddCamera={() => setIsAddCameraOpen(true)}
              onAddDemoCamera={handleAddDemoCamera}
            />
          </section>

          {/* Tabbed Inspector Rail */}
          {isInspectorOpen && (
            <aside className="w-full">
              <InspectorDock
                logs={logs}
                amfvData={amfvData}
                cameras={cameras}
                selectedCameraId={selectedCameraId}
                onSelectCamera={(id) => setSelectedCameraId(id)}
                onClearLogs={handleClearLogs}
                onExportCsv={handleExportCsv}
                onExportPdf={handleExportPdf}
                onExportBundle={handleExportBundle}
                onViewSnapshot={(url) => setZoomedImageUrl(url)}
                onOpenAddCamera={() => setIsAddCameraOpen(true)}
              />
            </aside>
          )}
        </div>
      </main>

      {/* System Status Footer */}
      <footer className="border-t border-border py-3 px-6 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-muted-foreground bg-background">
        <div className="flex items-center gap-2">
          <span>Enterprise Hotel CCTV Monitoring</span>
          <span>&bull;</span>
          <span>YOLOv8 + AMFV 10-Frame Filter</span>
        </div>
        <div className="flex items-center gap-1.5">
          <Badge variant="outline">shadcn/ui</Badge>
          <Badge variant="outline">React 19</Badge>
          <Badge variant="outline">Tailwind</Badge>
          <Badge variant="outline">FastAPI</Badge>
        </div>
      </footer>

      {/* Modals */}
      <AddCameraModal
        isOpen={isAddCameraOpen}
        onClose={() => setIsAddCameraOpen(false)}
        onCameraAdded={() => {
          fetchCameras();
          fetchTelemetry();
        }}
      />

      <AnalyticsModal
        isOpen={isAnalyticsOpen}
        onClose={() => setIsAnalyticsOpen(false)}
        selectedCameraId={selectedCameraId}
      />

      <SnapshotGalleryModal
        isOpen={isGalleryOpen}
        onClose={() => setIsGalleryOpen(false)}
        selectedCameraId={selectedCameraId}
        onZoomImage={(url) => setZoomedImageUrl(url)}
      />

      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
      />

      <CentralConnectModal
        isOpen={isCentralOpen}
        onClose={() => setIsCentralOpen(false)}
        onStatusChange={setCentralStatus}
      />

      {/* High-Resolution Evidence Zoom Dialog */}
      <Dialog open={Boolean(zoomedImageUrl)} onOpenChange={(open) => !open && setZoomedImageUrl(null)}>
        <DialogContent className="max-w-4xl p-0 gap-0 overflow-hidden">
          <DialogHeader className="p-4 border-b border-border text-left">
            <DialogTitle className="text-sm">Full-Resolution Violation Evidence Snapshot</DialogTitle>
          </DialogHeader>
          <div className="p-2 bg-black flex items-center justify-center max-h-[75vh]">
            {zoomedImageUrl && (
              <img
                src={zoomedImageUrl}
                alt="Zoomed Evidence"
                className="max-h-[70vh] w-auto object-contain rounded"
              />
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
