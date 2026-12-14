import type { ReactNode } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '@clerk/clerk-react';
import { getEmbeddedMode } from '../api';
import { needsFrontDoor } from './entryLogic';

/** Stands outside the app's shell, so nothing inside has asked who the person is (which would store "guest") before the question is settled. */
export function RequireEntry({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn } = useAuth();
  if (!isLoaded) return null;
  if (needsFrontDoor(!!isSignedIn, localStorage.getItem('principal'), getEmbeddedMode())) return <Navigate to="/" replace />;
  return children;
}
