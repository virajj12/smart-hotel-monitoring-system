import React, { useState, useEffect } from 'react';
import { Video, RefreshCw, Check, AlertCircle } from 'lucide-react';
import { 
  Dialog, 
  DialogContent, 
  DialogHeader, 
  DialogTitle, 
  DialogDescription, 
  DialogFooter 
} from './ui/dialog';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Label } from './ui/label';
import { Tabs, TabsList, TabsTrigger } from './ui/tabs';
import { Badge } from './ui/badge';
import { toast } from './ui/sonner';
import { api } from '../services/api';

const RTSP_PRESETS = {
  generic: { label: 'Generic RTSP Stream', path: '/live' },
  mobile: { label: 'Mobile IP Webcam (Android/iOS)', path: '/h264_pcm.sdp' },
  hikvision: { label: 'Hikvision IP Camera', path: '/Streaming/Channels/101' },
  dahua: { label: 'Dahua / Imou Camera', path: '/cam/realmonitor?channel=1&subtype=0' },
  reolink: { label: 'Reolink IP Camera', path: '/h264Preview_01_main' },
};

export default function AddCameraModal({ isOpen, onClose, onCameraAdded }) {
  const [sourceType, setSourceType] = useState('rtsp');
  const [name, setName] = useState('');
  const [location, setLocation] = useState('');

  // RTSP fields
  const [brand, setBrand] = useState('generic');
  const [ip, setIp] = useState('192.168.1.100');
  const [port, setPort] = useState('554');
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [rtspPath, setRtspPath] = useState('/live');

  // Other types
  const [httpUrl, setHttpUrl] = useState('http://127.0.0.1:8080/video');
  const [webcamIndex, setWebcamIndex] = useState('0');
  const [filePath, setFilePath] = useState('demo1.mp4');
  const [mirror, setMirror] = useState(false);

  // Testing & Submit state
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (RTSP_PRESETS[brand]) {
      setRtspPath(RTSP_PRESETS[brand].path);
      if (brand === 'mobile') {
        setPort('8080');
        setUsername('');
        setPassword('');
      } else {
        setPort('554');
        if (!username) setUsername('admin');
      }
    }
  }, [brand]);

  const constructSourceUrl = () => {
    if (sourceType === 'rtsp') {
      const auth = username && password ? `${encodeURIComponent(username)}:${encodeURIComponent(password)}@` : '';
      return `rtsp://${auth}${ip}:${port}${rtspPath.startsWith('/') ? rtspPath : `/${rtspPath}`}`;
    }
    if (sourceType === 'http') {
      let url = httpUrl.trim();
      if (url && (url.startsWith('http://') || url.startsWith('https://'))) {
        try {
          const parsed = new URL(url);
          if (parsed.pathname === '' || parsed.pathname === '/') {
            url = url.replace(/\/$/, '') + '/video';
          }
        } catch (e) {}
      }
      return url;
    }
    if (sourceType === 'webcam') return webcamIndex;
    if (sourceType === 'file') return filePath;
    return '';
  };

  const handleTestConnection = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const source = constructSourceUrl();
      const res = await api.testCamera(source, sourceType, mirror);
      setTestResult(res);
    } catch (err) {
      setTestResult({ success: false, error: err.message });
    } finally {
      setTesting(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload = {
        name: name.trim() || `Camera (${sourceType.toUpperCase()})`,
        location: location.trim() || 'Kitchen',
        source_type: sourceType,
        source: constructSourceUrl(),
        mirror,
        username,
        password,
      };

      if (sourceType === 'rtsp') {
        payload.ip = ip;
        payload.port = parseInt(port) || 554;
        payload.path = rtspPath;
      } else if (sourceType === 'file') {
        payload.file_path = filePath;
      }

      await api.addCamera(payload);
      toast.success(`Camera "${payload.name}" attached successfully!`);
      onCameraAdded();
      onClose();
    } catch (err) {
      toast.error(`Failed to add camera: ${err.message}`);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <Video className="h-4 w-4 text-muted-foreground" />
            <DialogTitle>Add CCTV Camera Stream</DialogTitle>
          </div>
          <DialogDescription>
            Connect an IP camera, mobile webcam, USB device, or video file for continuous monitoring.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4 pt-1">
          {/* Source Type Tabs */}
          <Tabs
            value={sourceType}
            onValueChange={(val) => {
              setSourceType(val);
              setMirror(val === 'webcam');
              setTestResult(null);
            }}
          >
            <TabsList className="grid w-full grid-cols-2 sm:grid-cols-4 h-auto sm:h-9 gap-1 sm:gap-0">
              <TabsTrigger value="rtsp">RTSP IP Cam</TabsTrigger>
              <TabsTrigger value="http">HTTP Stream</TabsTrigger>
              <TabsTrigger value="webcam">USB Webcam</TabsTrigger>
              <TabsTrigger value="file">Video File</TabsTrigger>
            </TabsList>
          </Tabs>

          {/* Common info */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label>Camera Name</Label>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Kitchen Main Feed"
              />
            </div>
            <div className="space-y-1.5">
              <Label>Surveillance Location</Label>
              <Input
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="Kitchen - Food Prep Counter"
              />
            </div>
          </div>

          {/* Conditional Fields */}
          {sourceType === 'rtsp' && (
            <div className="space-y-3 p-3 rounded-lg border border-border bg-muted/30">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1.5">
                  <Label>Camera Brand / Preset</Label>
                  <select
                    value={brand}
                    onChange={(e) => setBrand(e.target.value)}
                    className="w-full h-9 px-3 text-xs sm:text-sm rounded-md border border-input bg-background text-foreground focus:outline-none focus:ring-1 focus:ring-ring"
                  >
                    {Object.entries(RTSP_PRESETS).map(([k, v]) => (
                      <option key={k} value={k}>{v.label}</option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <Label>IP Address</Label>
                  <Input
                    value={ip}
                    onChange={(e) => setIp(e.target.value)}
                    placeholder="192.168.1.100"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="space-y-1.5">
                  <Label>RTSP Port</Label>
                  <Input
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                    placeholder="554"
                    className="tabular-nums"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label>Username</Label>
                  <Input
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="admin"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label>Password</Label>
                  <Input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                  />
                </div>
              </div>

              <div className="space-y-1">
                <Label>Stream Subpath</Label>
                <Input
                  value={rtspPath}
                  onChange={(e) => setRtspPath(e.target.value)}
                  placeholder="/live"
                />
              </div>
            </div>
          )}

          {sourceType === 'http' && (
            <div className="space-y-2 p-3 rounded-lg border border-border bg-muted/30">
              <div className="flex items-center justify-between">
                <Label>HTTP / MJPEG Stream URL</Label>
                <button
                  type="button"
                  onClick={() => setHttpUrl('http://127.0.0.1:8080/video')}
                  className="text-xs text-muted-foreground hover:text-foreground underline"
                >
                  Use Mobile Server (8080)
                </button>
              </div>
              <Input
                value={httpUrl}
                onChange={(e) => setHttpUrl(e.target.value)}
                placeholder="http://127.0.0.1:8080/video"
              />
              <p className="text-xs text-muted-foreground">
                Works with mobile_stream_server (http://127.0.0.1:8080/video) or IP Webcam Android.
              </p>
            </div>
          )}

          {sourceType === 'webcam' && (
            <div className="space-y-2 p-3 rounded-lg border border-border bg-muted/30">
              <Label>Webcam Device Index</Label>
              <Input
                value={webcamIndex}
                onChange={(e) => setWebcamIndex(e.target.value)}
                placeholder="0"
                className="tabular-nums"
              />
              <p className="text-xs text-muted-foreground">
                Default primary camera is usually index 0.
              </p>
            </div>
          )}

          <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer select-none px-1">
            <input
              type="checkbox"
              checked={mirror}
              onChange={(e) => setMirror(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-border accent-primary"
            />
            <span>Flip feed horizontally (un-mirror laptop / front webcams)</span>
          </label>

          {sourceType === 'file' && (
            <div className="space-y-1.5 p-3 rounded-lg border border-border bg-muted/30">
              <Label>Video File Path</Label>
              <Input
                value={filePath}
                onChange={(e) => setFilePath(e.target.value)}
                placeholder="demo1.mp4"
              />
              <p className="text-xs text-muted-foreground">
                Enter relative or absolute path (e.g. demo1.mp4). Video loops continuously.
              </p>
            </div>
          )}

          {/* Constructed URL Preview & Test */}
          <div className="rounded-lg border border-border bg-muted/30 p-3">
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-xs font-medium text-muted-foreground">Connection URI</span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleTestConnection}
                disabled={testing}
                className="h-6 px-2 text-xs gap-1"
              >
                <RefreshCw className={`h-3 w-3 ${testing ? 'animate-spin' : ''}`} />
                <span>{testing ? 'Testing...' : 'Test Connection'}</span>
              </Button>
            </div>
            <div className="text-xs text-foreground truncate bg-background/60 border border-border px-2.5 py-1.5 rounded">
              {constructSourceUrl() || 'Incomplete Configuration'}
            </div>

            {testResult && (
              <div className={`mt-2 flex items-center gap-1.5 text-xs ${testResult.success ? 'text-emerald-400' : 'text-rose-400'}`}>
                {testResult.success ? <Check className="h-3.5 w-3.5" /> : <AlertCircle className="h-3.5 w-3.5" />}
                <span>
                  {testResult.success ? `Stream Verified (${testResult.resolution || 'Active'})` : `Connection failed: ${testResult.error || 'Timed out'}`}
                </span>
              </div>
            )}
          </div>

          <DialogFooter className="pt-2">
            <Button type="button" variant="outline" size="sm" onClick={onClose} className="text-zinc-300 border-zinc-800 hover:bg-zinc-900">
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={submitting} className="bg-white text-zinc-950 hover:bg-zinc-200">
              {submitting ? 'Connecting...' : 'Add Camera Stream'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
