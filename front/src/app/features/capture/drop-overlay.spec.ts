import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import { CaptureService } from '../../core/capture/capture.service';
import { DropOverlayComponent, isOwnDropZone, OWN_DROP_ATTRIBUTE } from './drop-overlay.component';

describe('isOwnDropZone', () => {
  it('detects drops inside an element handling files itself (notes editor)', () => {
    const zone = document.createElement('div');
    zone.setAttribute(OWN_DROP_ATTRIBUTE, '');
    const line = document.createElement('span');
    zone.append(line);
    document.body.append(zone);
    expect(isOwnDropZone(line)).toBe(true);
    zone.remove();
  });

  it('lets the global upload overlay handle other drops', () => {
    const element = document.createElement('div');
    document.body.append(element);
    expect(isOwnDropZone(element)).toBe(false);
    expect(isOwnDropZone(null)).toBe(false);
    element.remove();
  });
});

/**
 * Build a file drag event (jsdom has no DataTransfer).
 *
 * @param type - Event type.
 * @returns Bubbling drag event carrying files.
 */
function fileDrag(type: string): DragEvent {
  const event = new Event(type, { bubbles: true, cancelable: true }) as DragEvent;
  Object.defineProperty(event, 'dataTransfer', { value: { types: ['Files'], files: [] } });
  return event;
}

describe('DropOverlayComponent', () => {
  let capture: { uploadOpen: ReturnType<typeof signal<boolean>>; openUpload: Mock };
  let overlay: { active: () => boolean };

  beforeEach(() => {
    capture = { uploadOpen: signal(false), openUpload: vi.fn() };
    TestBed.configureTestingModule({ providers: [{ provide: CaptureService, useValue: capture }] });
    overlay = TestBed.createComponent(DropOverlayComponent).componentInstance as unknown as {
      active: () => boolean;
    };
  });

  it('hides after a drop stopped by its target (compose editor)', () => {
    const zone = document.createElement('div');
    zone.addEventListener('drop', (event) => {
      event.stopPropagation();
    });
    document.body.append(zone);
    zone.dispatchEvent(fileDrag('dragenter'));
    expect(overlay.active()).toBe(true);
    zone.dispatchEvent(fileDrag('drop'));
    expect(overlay.active()).toBe(false);
    zone.remove();
  });

  it('leaves drops on own drop zones (compose form) to them', () => {
    const zone = document.createElement('div');
    zone.setAttribute(OWN_DROP_ATTRIBUTE, '');
    document.body.append(zone);
    zone.dispatchEvent(fileDrag('dragenter'));
    zone.dispatchEvent(fileDrag('dragover'));
    expect(overlay.active()).toBe(false);
    zone.dispatchEvent(fileDrag('drop'));
    expect(capture.openUpload).not.toHaveBeenCalled();
    zone.remove();
  });

  it('hides when the drag is cancelled', () => {
    window.dispatchEvent(fileDrag('dragenter'));
    window.dispatchEvent(new Event('dragend'));
    expect(overlay.active()).toBe(false);
  });
});
