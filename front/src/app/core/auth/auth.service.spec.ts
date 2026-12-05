import { HttpErrorResponse } from '@angular/common/http';
import { AUTH_REQUIRED_DETAIL, isAuthRequired, safeNextUrl } from './auth.service';

describe('safeNextUrl', () => {
  it('keeps in-app paths', () => {
    expect(safeNextUrl('/mail?box=inbox')).toBe('/mail?box=inbox');
  });

  it('rejects external, missing and login targets', () => {
    expect(safeNextUrl('//evil.example')).toBe('/');
    expect(safeNextUrl('https://evil.example')).toBe('/');
    expect(safeNextUrl(null)).toBe('/');
    expect(safeNextUrl('/login?next=/home')).toBe('/');
  });
});

describe('isAuthRequired', () => {
  it('matches only the backend 401 auth_required', () => {
    expect(
      isAuthRequired(
        new HttpErrorResponse({ status: 401, error: { detail: AUTH_REQUIRED_DETAIL } }),
      ),
    ).toBe(true);
    expect(
      isAuthRequired(new HttpErrorResponse({ status: 403, error: { detail: 'Wrong password.' } })),
    ).toBe(false);
    expect(isAuthRequired(new HttpErrorResponse({ status: 401, error: 'nope' }))).toBe(false);
    expect(isAuthRequired(new Error('boom'))).toBe(false);
  });
});
