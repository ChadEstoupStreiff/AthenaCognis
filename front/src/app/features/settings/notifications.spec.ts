import type { NotificationEndpointKind, NotificationRoute } from '@domain/contracts';
import {
  endpointError,
  parseEndpoints,
  parseRoutes,
  routeError,
  upsertById,
  withoutEndpoint,
} from './notifications';

const NTFY: NotificationEndpointKind = {
  key: 'ntfy',
  label: 'ntfy',
  fields: [
    {
      key: 'server',
      label: 'Server',
      required: true,
      secret: false,
      is_url: true,
      placeholder: '',
    },
    { key: 'topic', label: 'Topic', required: true, secret: false, is_url: false, placeholder: '' },
    { key: 'token', label: 'Token', required: false, secret: true, is_url: false, placeholder: '' },
  ],
};

const ROUTE: NotificationRoute = {
  id: 'route-1',
  name: 'Boss',
  enabled: true,
  events: ['mail.received'],
  conditions: [],
  match: 'all',
  endpoints: ['a', 'b'],
  priority: 'normal',
  title: '',
  message: '',
};

describe('Notification settings', () => {
  it('reads stored endpoints and routes with defaults', () => {
    expect(
      parseEndpoints([{ id: 'a', name: 'A', kind: 'ntfy', options: { topic: 't', n: 1 } }, 'x']),
    ).toEqual([
      { id: 'a', name: 'A', kind: 'ntfy', enabled: true, options: { topic: 't', n: '' } },
    ]);
    const [route] = parseRoutes([
      {
        id: 'r',
        name: 'R',
        events: ['*'],
        priority: 'urgent',
        conditions: [{ field: 'f', operator: 'bad' }],
      },
    ]);
    expect(route?.priority).toBe('normal');
    expect(route?.match).toBe('all');
    expect(route?.conditions).toEqual([]);
    expect(parseRoutes(null)).toEqual([]);
  });

  it('requires the fields of the endpoint kind and http URLs', () => {
    const endpoint = {
      id: 'a',
      name: 'Phone',
      kind: 'ntfy',
      enabled: true,
      options: { server: 'https://ntfy.sh', topic: 't' },
    };
    expect(endpointError(endpoint, NTFY)).toBeNull();
    expect(endpointError(endpoint, undefined)).toBe('Pick a kind.');
    expect(endpointError({ ...endpoint, options: { server: 'https://x' } }, NTFY)).toContain(
      'Topic',
    );
    expect(
      endpointError({ ...endpoint, options: { server: 'ntfy.sh', topic: 't' } }, NTFY),
    ).toContain('http');
  });

  it('checks route completeness', () => {
    expect(routeError(ROUTE)).toBeNull();
    expect(routeError({ ...ROUTE, events: [] })).toContain('event');
    expect(routeError({ ...ROUTE, endpoints: [] })).toContain('endpoint');
    expect(
      routeError({ ...ROUTE, conditions: [{ field: ' ', operator: 'equals', value: '' }] }),
    ).toContain('field');
  });

  it('upserts by id and drops deleted endpoints from routes', () => {
    expect(upsertById([{ id: 'a', v: 1 }], { id: 'a', v: 2 })).toEqual([{ id: 'a', v: 2 }]);
    expect(upsertById([{ id: 'a', v: 1 }], { id: 'b', v: 2 })).toHaveLength(2);
    expect(withoutEndpoint([ROUTE], 'a')[0]?.endpoints).toEqual(['b']);
  });
});
