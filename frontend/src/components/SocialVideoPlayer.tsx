"use client";

import { useEffect, useRef, useState } from "react";
import { Maximize, Minimize, Pause, Play, Volume2, VolumeX } from "lucide-react";

function formatTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function parseClipRange(src: string): { cleanSrc: string; clipStart: number; clipEnd: number | null } {
  const hashIdx = src.indexOf("#t=");
  if (hashIdx === -1) return { cleanSrc: src, clipStart: 0, clipEnd: null };
  const cleanSrc = src.slice(0, hashIdx);
  const frag = src.slice(hashIdx + 3);
  const [sStr, eStr] = frag.split(",");
  const s = Number(sStr);
  const e = Number(eStr);
  const clipStart = Number.isFinite(s) && s >= 0 ? s : 0;
  const clipEnd = Number.isFinite(e) && e > clipStart ? e : null;
  return { cleanSrc, clipStart, clipEnd };
}

export function SocialVideoPlayer({ src }: { src: string }) {
  const { cleanSrc, clipStart, clipEnd } = parseClipRange(src);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const userPausedRef = useRef(false);

  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(true);
  const [rawDuration, setRawDuration] = useState(0);
  const [currentTime, setCurrentTime] = useState(clipStart);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [hovered, setHovered] = useState(false);

  const effectiveEnd = clipEnd !== null ? (rawDuration > 0 ? Math.min(clipEnd, rawDuration) : clipEnd) : rawDuration;
  const clipDuration = Math.max(0, effectiveEnd - clipStart);
  const relCurrent = Math.max(0, Math.min(currentTime - clipStart, clipDuration));

  useEffect(() => {
    const video = videoRef.current;
    const container = containerRef.current;
    if (!video || !container) return;

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting && entry.intersectionRatio >= 0.55) {
            if (!userPausedRef.current) {
              void video.play().catch(() => {});
            }
          } else {
            video.pause();
            userPausedRef.current = false;
          }
        }
      },
      { threshold: [0, 0.55, 0.85] }
    );

    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    function onFsChange() {
      setIsFullscreen(Boolean(document.fullscreenElement));
    }
    document.addEventListener("fullscreenchange", onFsChange);
    return () => document.removeEventListener("fullscreenchange", onFsChange);
  }, []);

  function togglePlay() {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) {
      userPausedRef.current = false;
      void video.play().catch(() => {});
    } else {
      userPausedRef.current = true;
      video.pause();
    }
  }

  function toggleMute() {
    const video = videoRef.current;
    if (!video) return;
    video.muted = !video.muted;
    setMuted(video.muted);
  }

  function handleSeek(nextRel: number) {
    const video = videoRef.current;
    if (!video) return;
    const clamped = Math.max(0, Math.min(nextRel, clipDuration));
    video.currentTime = clipStart + clamped;
    setCurrentTime(clipStart + clamped);
  }

  async function toggleFullscreen() {
    const container = containerRef.current;
    if (!container) return;
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else {
        await container.requestFullscreen();
      }
    } catch {
      // ignore fullscreen errors
    }
  }

  const progress = clipDuration > 0 ? Math.min(100, (relCurrent / clipDuration) * 100) : 0;
  const showControls = !playing || hovered;

  return (
    <div
      ref={containerRef}
      data-theme-keep-dark="true"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      className="group relative mx-auto overflow-hidden rounded-xl border border-white/[0.08] bg-black"
    >
      <video
        ref={videoRef}
        src={cleanSrc}
        muted={muted}
        loop={clipEnd === null}
        playsInline
        preload="metadata"
        onClick={togglePlay}
        onPlay={() => {
          const v = videoRef.current;
          if (v && (v.currentTime < clipStart || (clipEnd !== null && v.currentTime >= clipEnd))) {
            v.currentTime = clipStart;
          }
          setPlaying(true);
        }}
        onPause={() => setPlaying(false)}
        onLoadedMetadata={(e) => {
          const dur = e.currentTarget.duration || 0;
          setRawDuration(dur);
          if (clipStart > 0) {
            e.currentTarget.currentTime = Math.min(clipStart, dur);
          }
        }}
        onTimeUpdate={(e) => {
          const t = e.currentTarget.currentTime || 0;
          if (clipEnd !== null && t >= effectiveEnd) {
            e.currentTarget.currentTime = clipStart;
            setCurrentTime(clipStart);
            return;
          }
          setCurrentTime(t);
        }}
        className="mx-auto max-h-[460px] w-full cursor-pointer object-contain"
      />

      {/* Center Play Overlay when Paused */}
      {!playing ? (
        <button
          type="button"
          onClick={togglePlay}
          aria-label="Putar video"
          className="absolute left-1/2 top-1/2 inline-flex h-14 w-14 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-white/25 bg-black/55 text-white backdrop-blur-sm transition-transform hover:scale-105 hover:bg-black/75"
        >
          <Play className="ml-0.5 h-6 w-6 fill-white" />
        </button>
      ) : null}

      {/* Floating Mute Quick Toggle (Always accessible while playing) */}
      {playing && !hovered ? (
        <button
          type="button"
          onClick={toggleMute}
          aria-label={muted ? "Nyalakan suara" : "Bisukan suara"}
          className="absolute bottom-3 right-3 inline-flex h-8 w-8 items-center justify-center rounded-full bg-black/60 text-white backdrop-blur-sm transition-colors hover:bg-black/80"
        >
          {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
        </button>
      ) : null}

      {/* Full Bottom Controls Overlay */}
      <div
        className={`absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent px-3 pb-2.5 pt-6 transition-opacity duration-200 ${
          showControls ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
      >
        <div className="mb-1.5 flex items-center gap-2">
          <input
            type="range"
            min={0}
            max={clipDuration || 0}
            step={0.1}
            value={relCurrent}
            onChange={(e) => handleSeek(Number(e.target.value))}
            aria-label="Posisi video"
            className="h-1 w-full cursor-pointer appearance-none rounded-full bg-white/25 accent-[#FF4655]"
            style={{
              background: `linear-gradient(to right, #FF4655 ${progress}%, rgba(255,255,255,0.25) ${progress}%)`,
            }}
          />
        </div>
        <div className="flex items-center justify-between gap-3 text-white">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={togglePlay}
              aria-label={playing ? "Jeda video" : "Putar video"}
              className="rounded-full p-1 transition-colors hover:bg-white/15"
            >
              {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 fill-white" />}
            </button>
            <span className="font-mono text-[11px] tabular-nums text-white/85">
              {formatTime(relCurrent)} / {formatTime(clipDuration)}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={toggleMute}
              aria-label={muted ? "Nyalakan suara" : "Bisukan suara"}
              className="rounded-full p-1 transition-colors hover:bg-white/15"
            >
              {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
            </button>
            <button
              type="button"
              onClick={() => void toggleFullscreen()}
              aria-label={isFullscreen ? "Keluar layar penuh" : "Layar penuh"}
              className="rounded-full p-1 transition-colors hover:bg-white/15"
            >
              {isFullscreen ? <Minimize className="h-4 w-4" /> : <Maximize className="h-4 w-4" />}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
