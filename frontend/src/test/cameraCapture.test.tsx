import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CameraCapture } from "../components/vision/CameraCapture";

const originalMediaDevicesDescriptor = Object.getOwnPropertyDescriptor(
  navigator,
  "mediaDevices"
);

function setMediaDevices(value: MediaDevices | undefined) {
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value,
  });
}

function makeMockStream() {
  const stop = vi.fn();
  const track = { stop } as unknown as MediaStreamTrack;
  const stream = {
    getTracks: () => [track],
  } as unknown as MediaStream;
  return { stream, stop };
}

describe("CameraCapture", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
  });

  afterEach(() => {
    if (originalMediaDevicesDescriptor) {
      Object.defineProperty(navigator, "mediaDevices", originalMediaDevicesDescriptor);
    } else {
      Reflect.deleteProperty(navigator, "mediaDevices");
    }
  });

  it("shows a friendly error when mediaDevices.getUserMedia is unavailable", async () => {
    setMediaDevices(undefined);

    render(
      <CameraCapture maxBytes={10 * 1024 * 1024} maxSizeMb={10} onCapture={vi.fn()} />
    );

    fireEvent.click(screen.getByRole("button", { name: /Open Camera/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /not supported in this browser or context/i
    );
  });

  it("shows a friendly error when camera permission is denied", async () => {
    const deniedError = new DOMException("Permission denied", "NotAllowedError");
    setMediaDevices({
      getUserMedia: vi.fn().mockRejectedValue(deniedError),
      enumerateDevices: vi.fn().mockResolvedValue([]),
    } as unknown as MediaDevices);

    render(
      <CameraCapture maxBytes={10 * 1024 * 1024} maxSizeMb={10} onCapture={vi.fn()} />
    );

    fireEvent.click(screen.getByRole("button", { name: /Open Camera/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Camera permission was denied/i
    );
  });

  it("opens video preview and stops all tracks when closed", async () => {
    const { stream, stop } = makeMockStream();
    const getUserMedia = vi.fn().mockResolvedValue(stream);
    setMediaDevices({
      getUserMedia,
      enumerateDevices: vi.fn().mockResolvedValue([
        { kind: "videoinput", deviceId: "cam-1" },
        { kind: "videoinput", deviceId: "cam-2" },
      ]),
    } as unknown as MediaDevices);

    const onClose = vi.fn();
    render(
      <CameraCapture
        maxBytes={10 * 1024 * 1024}
        maxSizeMb={10}
        onCapture={vi.fn()}
        onClose={onClose}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /Open Camera/i }));

    expect(await screen.findByLabelText(/Camera preview/i)).toBeInTheDocument();
    expect(getUserMedia).toHaveBeenCalledWith({
      video: { facingMode: "environment" },
      audio: false,
    });
    expect(await screen.findByRole("button", { name: /Switch Camera/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Close Camera/i }));

    await waitFor(() => {
      expect(stop).toHaveBeenCalledTimes(1);
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
