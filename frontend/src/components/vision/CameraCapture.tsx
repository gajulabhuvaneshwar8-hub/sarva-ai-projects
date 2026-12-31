import { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  RefreshCw,
  RotateCcw,
  X,
} from "lucide-react";

export interface CameraCaptureProps {
  maxBytes: number;
  maxSizeMb: number;
  onCapture: (file: File) => void;
  onClose?: () => void;
  autoStart?: boolean;
  disabled?: boolean;
}

type FacingMode = "environment" | "user";

function mapCameraError(err: unknown): string {
  if (err instanceof DOMException || (err && typeof err === "object" && "name" in err)) {
    const name = String((err as { name?: unknown }).name ?? "");
    if (name === "NotAllowedError" || name === "PermissionDeniedError") {
      return "Camera permission was denied. Allow camera access in your browser settings or upload an image file instead.";
    }
    if (name === "NotFoundError" || name === "DevicesNotFoundError") {
      return "No camera device was found on this device. Please upload an image file instead.";
    }
    if (name === "NotReadableError" || name === "TrackStartError") {
      return "Your camera is currently in use by another application. Close other camera apps and try again.";
    }
    if (name === "SecurityError") {
      return "Camera access requires a secure context (HTTPS or localhost). Please upload an image file instead.";
    }
  }
  return "Unable to access the camera. Please try again or upload an image file instead.";
}

function canvasToJpegBlob(canvas: HTMLCanvasElement, quality: number): Promise<Blob | null> {
  return new Promise((resolve) => {
    canvas.toBlob((blob) => resolve(blob), "image/jpeg", quality);
  });
}

export function CameraCapture({
  maxBytes,
  maxSizeMb,
  onCapture,
  onClose,
  autoStart = false,
  disabled = false,
}: CameraCaptureProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const mountedRef = useRef(true);

  const [facingMode, setFacingMode] = useState<FacingMode>("environment");
  const [isActive, setIsActive] = useState(false);
  const [isStarting, setIsStarting] = useState(false);
  const [isCapturing, setIsCapturing] = useState(false);
  const [hasMultipleCameras, setHasMultipleCameras] = useState(false);
  const [capturedFile, setCapturedFile] = useState<File | null>(null);
  const [capturedUrl, setCapturedUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const stopStream = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore track stop errors during cleanup
        }
      });
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  const clearCaptured = useCallback(() => {
    setCapturedFile(null);
    setCapturedUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
  }, []);

  const attachStreamToVideo = useCallback(async (stream: MediaStream) => {
    const video = videoRef.current;
    if (!video) return;
    video.srcObject = stream;
    try {
      await video.play();
    } catch {
      // autoplay may be blocked in tests or headless contexts; preview stays attached
    }
  }, []);

  const refreshCameraCount = useCallback(async () => {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.enumerateDevices) {
      return;
    }
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      if (!mountedRef.current) return;
      const videoInputs = devices.filter((d) => d.kind === "videoinput");
      setHasMultipleCameras(videoInputs.length > 1);
    } catch {
      // ignore enumeration errors
    }
  }, []);

  const startCamera = useCallback(
    async (targetFacing: FacingMode) => {
      setError(null);
      clearCaptured();
      stopStream();

      if (
        typeof navigator === "undefined" ||
        !navigator.mediaDevices ||
        typeof navigator.mediaDevices.getUserMedia !== "function"
      ) {
        setIsActive(false);
        setError(
          "Camera access is not supported in this browser or context (requires HTTPS or localhost). Please upload an image file instead."
        );
        return;
      }

      setIsStarting(true);
      let stream: MediaStream | null = null;
      try {
        try {
          stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: targetFacing },
            audio: false,
          });
        } catch (firstErr) {
          const errName =
            firstErr && typeof firstErr === "object" && "name" in firstErr
              ? String((firstErr as { name?: unknown }).name ?? "")
              : "";
          // Fall back gracefully when requested facingMode is unavailable (e.g., laptop webcam).
          if (
            errName === "OverconstrainedError" ||
            errName === "ConstraintNotSatisfiedError"
          ) {
            stream = await navigator.mediaDevices.getUserMedia({
              video: true,
              audio: false,
            });
          } else {
            throw firstErr;
          }
        }

        if (!mountedRef.current) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }

        streamRef.current = stream;
        setFacingMode(targetFacing);
        setIsActive(true);
        await attachStreamToVideo(stream);
        void refreshCameraCount();
      } catch (err) {
        if (stream) {
          stream.getTracks().forEach((track) => track.stop());
        }
        if (!mountedRef.current) return;
        setIsActive(false);
        setError(mapCameraError(err));
      } finally {
        if (mountedRef.current) {
          setIsStarting(false);
        }
      }
    },
    [attachStreamToVideo, clearCaptured, refreshCameraCount, stopStream]
  );

  // Attach stream if the <video> element mounts after state flips to active.
  useEffect(() => {
    if (isActive && streamRef.current && videoRef.current && !videoRef.current.srcObject) {
      void attachStreamToVideo(streamRef.current);
    }
  }, [attachStreamToVideo, isActive]);

  useEffect(() => {
    mountedRef.current = true;
    if (autoStart) {
      void startCamera("environment");
    }
    return () => {
      mountedRef.current = false;
      stopStream();
    };
    // Intentionally run once on mount/unmount so autoStart doesn't re-trigger on prop churn.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    return () => {
      if (capturedUrl) {
        URL.revokeObjectURL(capturedUrl);
      }
    };
  }, [capturedUrl]);

  const handleCapture = async () => {
    const video = videoRef.current;
    if (!video || !isActive) return;

    const width = video.videoWidth || 1280;
    const height = video.videoHeight || 720;
    if (width <= 0 || height <= 0) {
      setError("Camera feed is not ready yet. Please wait a moment and try again.");
      return;
    }

    setIsCapturing(true);
    setError(null);
    try {
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        setError("Unable to capture photo in this browser. Please upload an image file instead.");
        return;
      }
      ctx.drawImage(video, 0, 0, width, height);

      let blob = await canvasToJpegBlob(canvas, 0.9);
      if (blob && blob.size > maxBytes) {
        // Retry with moderate JPEG compression before failing size limit.
        blob = await canvasToJpegBlob(canvas, 0.72);
      }

      if (!blob || blob.size === 0) {
        setError("Failed to encode the captured photo. Please try again.");
        return;
      }
      if (blob.size > maxBytes) {
        setError(
          `Captured photo exceeds the maximum allowed size of ${maxSizeMb} MB. Move closer or upload a smaller image.`
        );
        return;
      }

      const file = new File([blob], `camera-capture-${Date.now()}.jpg`, {
        type: "image/jpeg",
      });

      // Stop live tracks while reviewing so the camera indicator turns off immediately.
      stopStream();
      setIsActive(false);
      setCapturedFile(file);
      setCapturedUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return URL.createObjectURL(file);
      });
    } finally {
      if (mountedRef.current) {
        setIsCapturing(false);
      }
    }
  };

  const handleSwitchCamera = () => {
    const nextFacing: FacingMode = facingMode === "environment" ? "user" : "environment";
    void startCamera(nextFacing);
  };

  const handleRetake = () => {
    void startCamera(facingMode);
  };

  const handleUsePhoto = () => {
    if (!capturedFile) return;
    stopStream();
    setIsActive(false);
    const chosen = capturedFile;
    clearCaptured();
    onCapture(chosen);
  };

  const handleClose = () => {
    stopStream();
    setIsActive(false);
    clearCaptured();
    setError(null);
    onClose?.();
  };

  return (
    <div
      className="space-y-3 rounded-xl border border-surface-border bg-surface-bg p-4"
      aria-label="Live camera capture"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
          <Camera className="h-3.5 w-3.5 text-brand-primary" aria-hidden="true" />
          Live Camera Capture
        </span>
        {onClose && (
          <button
            type="button"
            onClick={handleClose}
            className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:text-ink-primary"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            Close Camera
          </button>
        )}
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300">
          {error}
        </p>
      )}

      {capturedUrl && capturedFile ? (
        <div className="space-y-3">
          <img
            src={capturedUrl}
            alt="Captured camera preview"
            className="max-h-72 w-full rounded-lg bg-slate-950/5 object-contain"
          />
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={handleUsePhoto}
              className="inline-flex items-center gap-1.5 rounded-xl bg-brand-primary px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-brand-hover disabled:opacity-60"
            >
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
              Use This Photo
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={handleRetake}
              className="inline-flex items-center gap-1.5 rounded-xl border border-surface-border px-3.5 py-2 text-xs font-medium text-ink-secondary transition-colors hover:text-ink-primary"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              Retake
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {isActive && (
            <div className="overflow-hidden rounded-lg bg-slate-950">
              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                aria-label="Camera preview"
                className="max-h-72 w-full object-contain"
              />
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            {!isActive && (
              <button
                type="button"
                disabled={disabled || isStarting}
                onClick={() => void startCamera(facingMode)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-brand-primary px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-brand-hover disabled:opacity-60"
              >
                <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                {isStarting ? "Opening Camera…" : "Open Camera"}
              </button>
            )}

            {isActive && (
              <>
                <button
                  type="button"
                  disabled={disabled || isCapturing}
                  onClick={() => void handleCapture()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-brand-primary px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-brand-hover disabled:opacity-60"
                >
                  <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                  {isCapturing ? "Capturing…" : "Capture Photo"}
                </button>
                {hasMultipleCameras && (
                  <button
                    type="button"
                    disabled={disabled || isStarting}
                    onClick={handleSwitchCamera}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-surface-border px-3.5 py-2 text-xs font-medium text-ink-secondary transition-colors hover:text-ink-primary"
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                    Switch Camera
                  </button>
                )}
              </>
            )}

            {!onClose && (isActive || capturedFile) && (
              <button
                type="button"
                onClick={handleClose}
                className="inline-flex items-center gap-1 rounded-xl border border-surface-border px-3 py-2 text-xs font-medium text-ink-secondary transition-colors hover:text-ink-primary"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                Close Camera
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
