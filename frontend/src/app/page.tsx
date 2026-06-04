'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { TravelBuddyAPI } from './lib/api';

export default function Home() {
  const router = useRouter();

  useEffect(() => {
    if (TravelBuddyAPI.isAuthenticated()) {
      router.replace('/chat');
    } else {
      router.replace('/login');
    }
  }, [router]);

  // Petit écran de chargement le temps de la redirection
  return (
    <div className="min-h-screen bg-[#F5F5F0] flex items-center justify-center">
      <div className="text-center">
        <div className="inline-block animate-spin rounded-full h-12 w-12 border-b-2 border-[#2D2D2D]"></div>
        <p className="mt-4 text-[#666]">Redirection...</p>
      </div>
    </div>
  );
}