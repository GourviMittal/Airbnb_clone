/* eslint-disable @next/next/no-img-element */
"use client";

import { ArrowDown, ArrowUp, GripVertical, ImagePlus, Link2, Star, Trash2, UploadCloud } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { photoUrl } from "@/lib/format";

const ALLOWED_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const MAX_BYTES = 5 * 1024 * 1024;
const MAX_PHOTOS = 20;

interface UploadJob {
  id: string;
  name: string;
  progress: number;
}

interface Props {
  listingId?: number;
  urls: string[];
  onChange: (urls: string[]) => void;
  onError: (message: string | null) => void;
  onUploadingChange?: (uploading: boolean) => void;
  urlInput?: string;
  onUrlInputChange?: (url: string) => void;
}

/** Airbnb-inspired multi-photo manager with drag-and-drop upload, progress, URL add, reorder, and cover selection. */
export function PhotoManager({
  listingId,
  urls,
  onChange,
  onError,
  onUploadingChange,
  urlInput,
  onUrlInputChange,
}: Props) {
  const [internalPhotoInput, setInternalPhotoInput] = useState("");
  const photoInput = urlInput !== undefined ? urlInput : internalPhotoInput;
  const setPhotoInput = (next: string) => {
    if (onUrlInputChange) onUrlInputChange(next);
    else setInternalPhotoInput(next);
  };
  const [dragActive, setDragActive] = useState(false);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [jobs, setJobs] = useState<UploadJob[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    onUploadingChange?.(jobs.length > 0);
  }, [jobs.length, onUploadingChange]);

  function addPhotoUrl() {
    const url = photoInput.trim();
    if (!url) return;
    if (url.startsWith("data:")) {
      onError("Base64 data URLs are not supported. Upload an image file or paste an http(s):// URL.");
      return;
    }
    if (!/^(\/uploads\/.+|https?:\/\/.+)/.test(url)) {
      onError("Paste a full image URL starting with http(s)://");
      return;
    }
    if (urls.includes(url)) {
      onError("This image is already added to your listing.");
      return;
    }
    if (urls.length >= MAX_PHOTOS) {
      onError(`You can attach up to ${MAX_PHOTOS} photos per listing.`);
      return;
    }
    onChange([...urls, url]);
    setPhotoInput("");
    onError(null);
  }

  async function uploadFiles(fileList: FileList | File[] | null) {
    const files = fileList ? Array.from(fileList) : [];
    if (!files.length) return;

    const remainingSlots = MAX_PHOTOS - urls.length;
    if (remainingSlots <= 0) {
      onError(`You can attach up to ${MAX_PHOTOS} photos per listing.`);
      return;
    }

    const accepted: File[] = [];
    for (const file of files) {
      if (file.type && !ALLOWED_TYPES.has(file.type)) {
        onError(`"${file.name}" is not a JPG, PNG, or WEBP image.`);
        continue;
      }
      if (file.size === 0) {
        onError(`"${file.name}" is empty.`);
        continue;
      }
      if (file.size > MAX_BYTES) {
        onError(`"${file.name}" exceeds the 5MB upload limit.`);
        continue;
      }
      accepted.push(file);
    }

    const batch = accepted.slice(0, remainingSlots);
    if (!batch.length) {
      if (fileInput.current) fileInput.current.value = "";
      return;
    }

    onError(null);
    const nextUrls = [...urls];
    for (let i = 0; i < batch.length; i++) {
      const file = batch[i];
      const jobId = `${Date.now()}-${i}-${file.name}`;
      setJobs((prev) => [...prev, { id: jobId, name: file.name, progress: 5 }]);
      try {
        const res = await api.uploadPhoto(file, {
          listingId,
          onProgress: (pct) =>
            setJobs((prev) => prev.map((j) => (j.id === jobId ? { ...j, progress: Math.max(5, pct) } : j))),
        });
        if (nextUrls.includes(res.url)) {
          onError(`"${file.name}" was already added (duplicate upload skipped).`);
        } else {
          nextUrls.push(res.url);
          onChange([...nextUrls]);
        }
      } catch (e) {
        onError(e instanceof Error ? e.message : `Failed to upload "${file.name}"`);
      } finally {
        setJobs((prev) => prev.filter((j) => j.id !== jobId));
      }
    }

    if (fileInput.current) fileInput.current.value = "";
  }

  function movePhoto(index: number, delta: number) {
    const target = index + delta;
    if (target < 0 || target >= urls.length) return;
    const next = [...urls];
    [next[index], next[target]] = [next[target], next[index]];
    onChange(next);
  }

  function reorderTo(from: number, to: number) {
    if (from === to || from < 0 || to < 0 || from >= urls.length || to >= urls.length) return;
    const next = [...urls];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    onChange(next);
  }

  function makeCover(index: number) {
    if (index <= 0 || index >= urls.length) return;
    reorderTo(index, 0);
  }

  function removePhoto(index: number) {
    onChange(urls.filter((_, j) => j !== index));
  }

  return (
    <div>
      <div className="mb-3 flex gap-2">
        <div className="flex flex-1 items-center gap-2 rounded-lg border border-line px-3 focus-within:border-ink">
          <Link2 className="h-4 w-4 text-muted" />
          <input
            aria-label="Image URL"
            value={photoInput}
            onChange={(e) => setPhotoInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), addPhotoUrl())}
            placeholder="https://images.unsplash.com/…"
            className="w-full bg-transparent py-3 outline-none"
          />
        </div>
        <button type="button" onClick={addPhotoUrl} className="rounded-lg bg-ink px-5 font-semibold text-bg">
          Add
        </button>
      </div>
      {photoInput.trim() !== "" && (
        <p className="mb-3 text-xs font-medium text-muted">
          Click <span className="font-semibold text-ink">Add</span> (or press Enter) to attach this photo URL before continuing.
        </p>
      )}

      <div
        role="button"
        tabIndex={0}
        onClick={() => fileInput.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), fileInput.current?.click())}
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragActive(false);
          uploadFiles(e.dataTransfer.files);
        }}
        className={`mb-6 flex w-full cursor-pointer flex-col items-center gap-2 rounded-xl border border-dashed py-10 transition ${
          dragActive ? "border-brand bg-brand/5 ring-2 ring-brand/30" : "border-ink/40 hover:bg-surface-soft"
        }`}
      >
        {dragActive ? (
          <UploadCloud className="text-brand h-10 w-10" strokeWidth={1.5} />
        ) : (
          <ImagePlus className="h-10 w-10" strokeWidth={1.25} />
        )}
        <span className="font-semibold">
          {jobs.length > 0 ? "Uploading photos…" : dragActive ? "Drop images to upload" : "Drag and drop photos here, or browse"}
        </span>
        <span className="text-xs text-muted">JPG, PNG or WEBP · up to 5MB each · max {MAX_PHOTOS} photos</span>
      </div>

      <input
        ref={fileInput}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        multiple
        hidden
        onChange={(e) => uploadFiles(e.target.files)}
      />

      {jobs.length > 0 && (
        <div className="mb-6 space-y-2 rounded-xl border border-line-soft bg-surface-soft/50 p-4">
          {jobs.map((job) => (
            <div key={job.id}>
              <div className="mb-1 flex justify-between text-xs font-semibold">
                <span className="truncate pr-3">{job.name}</span>
                <span>{job.progress}%</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-line-soft">
                <div className="bg-brand h-full transition-all" style={{ width: `${job.progress}%` }} />
              </div>
            </div>
          ))}
        </div>
      )}

      {urls.length > 0 && (
        <p className="mb-3 text-xs text-muted">
          {urls.length} / {MAX_PHOTOS} photos · Drag cards or use arrows to reorder. The first photo is your cover image.
        </p>
      )}

      <div className="grid grid-cols-2 gap-3">
        {urls.map((url, i) => (
          <div
            key={`${url}-${i}`}
            draggable
            onDragStart={() => setDragIndex(i)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (dragIndex !== null) reorderTo(dragIndex, i);
              setDragIndex(null);
            }}
            onDragEnd={() => setDragIndex(null)}
            className={`group relative overflow-hidden rounded-xl bg-surface-soft ${
              i === 0 ? "col-span-2 aspect-[16/9]" : "aspect-square"
            } ${dragIndex === i ? "opacity-60 ring-2 ring-ink" : ""}`}
          >
            <img src={photoUrl(url, 800)} alt={`Listing photo ${i + 1}`} className="h-full w-full object-cover" />
            <div className="absolute left-3 top-3 flex items-center gap-1.5">
              {i === 0 ? (
                <span className="inline-flex items-center gap-1 rounded-md bg-white px-2.5 py-1 text-xs font-semibold text-[#222] shadow">
                  <Star className="h-3 w-3 fill-current" /> Cover photo
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => makeCover(i)}
                  className="inline-flex items-center gap-1 rounded-md bg-white/95 px-2.5 py-1 text-xs font-semibold text-[#222] shadow hover:bg-white"
                >
                  <Star className="h-3 w-3" /> Make cover
                </button>
              )}
            </div>
            <div className="absolute right-2 top-2 flex gap-1">
              <span
                title="Drag to reorder"
                className="hidden cursor-grab items-center rounded-full bg-white/90 p-1.5 text-[#222] shadow sm:inline-flex"
              >
                <GripVertical className="h-4 w-4" />
              </span>
              {i > 0 && (
                <button
                  type="button"
                  aria-label="Move earlier"
                  onClick={() => movePhoto(i, -1)}
                  className="rounded-full bg-white/90 p-1.5 text-[#222] shadow hover:bg-white"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              )}
              {i < urls.length - 1 && (
                <button
                  type="button"
                  aria-label="Move later"
                  onClick={() => movePhoto(i, 1)}
                  className="rounded-full bg-white/90 p-1.5 text-[#222] shadow hover:bg-white"
                >
                  <ArrowDown className="h-4 w-4" />
                </button>
              )}
              <button
                type="button"
                aria-label="Remove photo"
                onClick={() => removePhoto(i)}
                className="rounded-full bg-white/90 p-1.5 text-[#222] shadow hover:bg-white"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
