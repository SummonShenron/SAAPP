import React, { createContext, useContext, useEffect, useState } from 'react';
import { useUser, useAuth } from '@clerk/clerk-react';

const UserContext = createContext<{ principal: string | null; isReady: boolean }>({ principal: null, isReady: false });

// The introduction written in index.html, read before React replaces it (on a link into the app the page has already removed it). It stays up while sign-in gets ready, so a search engine
// that runs the page records what the page is about and not a bare "Loading session...".
const intro = typeof document === 'undefined' ? '' : document.getElementById('intro')?.outerHTML ?? '';

export const UserProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, isLoaded } = useUser();
  const [isReady, setIsReady] = useState(false);
  
  useEffect(() => {
    if (isLoaded) {
      // Set the principal once user is loaded
      if (user?.primaryEmailAddress?.emailAddress) {
        localStorage.setItem('principal', user.primaryEmailAddress.emailAddress);
      }
      setIsReady(true);
    }
  }, [isLoaded, user]);

  return (
    <UserContext.Provider value={{ principal: localStorage.getItem('principal'), isReady }}>
      {isReady ? children : intro ? (
        <>
          <div dangerouslySetInnerHTML={{ __html: intro }} />
          <p style={{ textAlign: 'center' }} role="status">Loading...</p>
        </>
      ) : <div>Loading session...</div>}
    </UserContext.Provider>
  );
};

export const useAppUser = () => useContext(UserContext);