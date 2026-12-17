import { describe, expect, it, vi } from 'vitest';

vi.mock('$lib/api-helpers.js', () => ({ apiRequest: vi.fn() }));

const { ROLES } = await import('./team.js');
const { ROLE_LABEL, ROLES_ELEGIBLES } = await import('$lib/v2/enums.js');

/**
 * Los roles que se pueden asignar desde Equipo y acceso (17/12/2026). El
 * backend acepta cinco (common/utils.py, ROLES); la pantalla ofrecía tres, y
 * para que un jefe entrara al Supervisor NOC había que hacerlo administrador.
 */
describe('Equipo y acceso: los roles', () => {
  it('se pueden asignar Supervisor y Operaciones', () => {
    expect(ROLES).toEqual(expect.arrayContaining(['SUPERVISOR', 'OPERACIONES']));
  });

  it('lo que la pantalla ofrece es exactamente lo que el servidor acepta', () => {
    expect([...ROLES_ELEGIBLES].sort()).toEqual([...ROLES].sort());
  });

  it('cada rol tiene su nombre en español: ninguna píldora queda vacía', () => {
    for (const rol of ROLES) expect(ROLE_LABEL[rol]).toBeTruthy();
  });

  it('el que viene marcado al invitar es el de menos permiso', () => {
    expect(ROLES_ELEGIBLES[0]).toBe('USER');
  });
});
