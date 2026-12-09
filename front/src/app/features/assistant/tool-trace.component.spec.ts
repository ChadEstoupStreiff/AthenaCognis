import { TestBed } from '@angular/core/testing';
import { ToolTraceComponent } from './tool-trace.component';

const CALLS = [
  { name: 'search_files', arguments: {}, ok: true, result: '2 files' },
  { name: 'create_task', arguments: {}, ok: false, result: 'error' },
];

describe('actions box', () => {
  it('counts actions and failures, open with a spinner while the answer runs', () => {
    const fixture = TestBed.createComponent(ToolTraceComponent);
    fixture.componentRef.setInput('calls', CALLS);
    fixture.componentRef.setInput('live', true);
    fixture.detectChanges();
    const box = (fixture.nativeElement as HTMLElement).querySelector('details.box');
    expect(box?.hasAttribute('open')).toBe(true);
    expect(box?.querySelector('summary')?.textContent).toContain('Working · 2 actions · 1 failed');
    fixture.componentRef.setInput('live', false);
    fixture.detectChanges();
    expect(box?.querySelector('summary')?.textContent.trim()).toBe('2 actions · 1 failed');
  });
});
