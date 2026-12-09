import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { ChatDock, isAssistantUrl, optionalRequest } from './chat-dock';

describe('optionalRequest', () => {
  it('maps the router-cleared input to no request', () => {
    expect(optionalRequest(undefined)).toBeNull();
    expect(optionalRequest(null)).toBeNull();
    const request = { files: ['/shared/a.md'], attachments: [] };
    expect(optionalRequest(request)).toBe(request);
  });
});

describe('ChatDock', () => {
  let dock: ChatDock;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    dock = TestBed.inject(ChatDock);
  });

  it('starts with the conversation list retracted', () => {
    expect(dock.listOpen()).toBe(false);
  });

  it('starts a new expanded conversation on chat about', () => {
    dock.session.set('old');
    dock.chatAbout({ files: ['/shared/a.md'], attachments: [] });
    expect(dock.started()).toBe(true);
    expect(dock.expanded()).toBe(true);
    expect(dock.session()).toBeUndefined();
    expect(dock.request()?.files).toEqual(['/shared/a.md']);
  });

  it('keeps the conversation when minimized, drops it when closed', () => {
    dock.chatAbout({ files: [], attachments: [] });
    dock.session.set('s1');
    dock.minimize();
    expect(dock.started()).toBe(true);
    expect(dock.session()).toBe('s1');
    dock.close();
    expect(dock.started()).toBe(false);
    expect(dock.session()).toBeUndefined();
  });

  it('detaches to the full assistant page', () => {
    const router = TestBed.inject(Router);
    const navigate = vi.spyOn(router, 'navigate').mockResolvedValue(true);
    dock.chatAbout({ files: [], attachments: [] });
    dock.session.set('s1');
    dock.detach();
    expect(navigate).toHaveBeenCalledWith(['/assistant'], { queryParams: { session: 's1' } });
    expect(dock.started()).toBe(false);
  });

  it('does not detach before the first message', () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);
    dock.chatAbout({ files: ['/shared/a.md'], attachments: [] });
    dock.detach();
    expect(navigate).not.toHaveBeenCalled();
    expect(dock.started()).toBe(true);
  });

  it('docks an existing conversation', () => {
    dock.chatAbout({ files: ['/shared/a.md'], attachments: [] });
    dock.dock('s2');
    expect(dock.session()).toBe('s2');
    expect(dock.request()).toBeNull();
    expect(dock.expanded()).toBe(true);
  });

  it('returns to the last page when docking from the full page', () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    dock.returnUrl.set('/mail?open=m1');
    dock.dockFromPage('s3');
    expect(dock.session()).toBe('s3');
    expect(navigate).toHaveBeenCalledWith('/mail?open=m1');
  });

  it('recognizes the assistant page', () => {
    const router = TestBed.inject(Router);
    expect(isAssistantUrl(router, '/assistant?session=s1')).toBe(true);
    expect(isAssistantUrl(router, '/mail?open=assistant')).toBe(false);
    expect(isAssistantUrl(router, '/')).toBe(false);
  });
});
