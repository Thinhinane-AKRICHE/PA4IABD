// components/Sidebar.tsx
'use client';

import { useEffect, useState } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { TravelBuddyAPI } from '../lib/api';

interface Conversation {
  thread_id: string;
  titre: string;
  updated_at: string;
}

interface SidebarProps {
  activeThreadId?: string | null;
  onNewConversation?: () => void;
  onSelectConversation?: (threadId: string) => void;
  refreshSignal?: number;
}

export default function Sidebar({
  activeThreadId,
  onNewConversation,
  onSelectConversation,
  refreshSignal,
}: SidebarProps) {
  const router = useRouter();
  const pathname = usePathname();
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [user, setUser] = useState<any>(null);
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [showUserMenu, setShowUserMenu] = useState(false);

  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 768) setIsSidebarOpen(false);
    };
    handleResize();
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  useEffect(() => {
    const savedUser = TravelBuddyAPI.getUser();
    if (savedUser) setUser(savedUser);
    checkApiStatus();
  }, []);

  useEffect(() => {
    loadConversations();
  }, [refreshSignal]);

  const loadConversations = async () => {
    try {
      const data = await TravelBuddyAPI.getConversations();
      setConversations(data.conversations || []);
    } catch (error) {
      console.error('Erreur chargement des conversations:', error);
    }
  };

  const checkApiStatus = async () => {
    const status = await TravelBuddyAPI.healthCheck();
    setApiStatus(status.status);
  };

  const goTo = (path: string) => {
    if (window.innerWidth < 768) setIsSidebarOpen(false);
    router.push(path);
  };

  const handleNewConversation = async () => {
    if (window.innerWidth < 768) setIsSidebarOpen(false);
    if (onNewConversation) {
      onNewConversation();
      return;
    }
    try {
      const result = await TravelBuddyAPI.newConversation();
      router.push(`/chat?thread=${result.thread_id}`);
    } catch (error) {
      console.error('Erreur lors de la création de conversation:', error);
    }
  };

  const handleSelectConversation = (tid: string) => {
    if (window.innerWidth < 768) setIsSidebarOpen(false);
    if (onSelectConversation) {
      onSelectConversation(tid);
    } else {
      router.push(`/chat?thread=${tid}`);
    }
  };

  const formatConvDate = (iso: string) => {
    const d = new Date(iso);
    return d.toLocaleString('fr-FR', {
      day: '2-digit', month: '2-digit',
      hour: '2-digit', minute: '2-digit',
    });
  };

  const handleDeleteConversation = async (tid: string, e: any) => {
    e.stopPropagation();
    if (!window.confirm('Supprimer cette conversation ? Cette action est définitive.')) return;
    try {
      await TravelBuddyAPI.deleteConversation(tid);
      setConversations((prev) => prev.filter((c) => c.thread_id !== tid));
    } catch (error) {
      console.error('Erreur suppression conversation:', error);
    }
  };

  const handleLogout = async () => {
    try {
      await TravelBuddyAPI.logout();
      window.location.replace('/login');
    } catch (error) {
      console.error('Erreur lors de la déconnexion:', error);
      window.location.replace('/login');
    }
  };

  const getDisplayName = () => {
    if (!user) return 'Chargement...';
    if (user.prenom && user.nom) return `${user.prenom} ${user.nom}`;
    if (user.nom) return user.nom;
    if (user.name) return user.name;
    if (user.email) return user.email.split('@')[0];
    return 'Utilisateur';
  };

  return (
    <>
      {isSidebarOpen && (
        <div
          className="fixed inset-0 bg-black/30 z-40 md:hidden"
          onClick={() => setIsSidebarOpen(false)}
        />
      )}

      <aside className={`
        ${isSidebarOpen ? 'w-64 translate-x-0' : 'w-0 -translate-x-full md:w-16 md:translate-x-0'}
        fixed md:relative z-50 h-full
        bg-white border-r border-[#E5E5DC] transition-all duration-300 flex flex-col overflow-hidden
      `}>
        <div className="p-4 border-b border-[#E5E5DC] flex items-center justify-between min-w-[64px]">
          {isSidebarOpen ? (
            <>
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-8 h-8 bg-gradient-to-br from-[#D4C5B0] to-[#C4B5A0] rounded-lg flex items-center justify-center flex-shrink-0">
                  <svg className="w-4 h-4 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
                  </svg>
                </div>
                <div className="min-w-0">
                  <h2 className="font-semibold text-[#2D2D2D] text-sm truncate">TravelBuddy</h2>
                  <p className="text-xs text-[#999]">AI Assistant</p>
                </div>
              </div>
              <button
                onClick={() => setIsSidebarOpen(false)}
                className="hidden md:flex p-1.5 hover:bg-[#F5F5F0] rounded-lg transition-colors flex-shrink-0"
                title="Réduire le menu"
              >
                <svg className="w-4 h-4 text-[#666]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M11 19l-7-7 7-7m8 14l-7-7 7-7" />
                </svg>
              </button>
            </>
          ) : (
            <button
              onClick={() => setIsSidebarOpen(true)}
              className="w-8 h-8 bg-gradient-to-br from-[#D4C5B0] to-[#C4B5A0] rounded-lg flex items-center justify-center mx-auto flex-shrink-0 hover:opacity-85 transition-opacity"
              title="Agrandir le menu"
            >
              <svg className="w-4 h-4 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
              </svg>
            </button>
          )}
        </div>

        <div className="p-3">
          <button
            onClick={handleNewConversation}
            className="w-full bg-white hover:bg-[#F5F5F0] border border-[#E5E5DC] rounded-lg p-2.5 flex items-center justify-center gap-2 transition-all duration-200"
            title="Nouveau chat"
          >
            <svg className="w-4 h-4 text-[#666] flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
            </svg>
            {isSidebarOpen && <span className="text-[#2D2D2D] text-sm font-medium">Nouveau chat</span>}
          </button>
        </div>

        <div className="px-3 pb-2 space-y-1">
          <button
            onClick={() => goTo('/dashboard')}
            title="Tableau de bord — suggestions de voyages"
            className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg transition-colors ${
              pathname === '/dashboard'
                ? 'bg-[#F5F0E8] text-[#8B7355] font-medium'
                : 'text-[#2D2D2D] hover:bg-[#F5F5F0]'
            }`}
          >
            <svg className="w-4 h-4 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
            </svg>
            {isSidebarOpen && <span className="text-sm">Tableau de bord</span>}
          </button>

          <button
            onClick={() => goTo('/voyages')}
            title="Mes voyages"
            className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg transition-colors ${
              pathname === '/voyages'
                ? 'bg-[#F5F0E8] text-[#8B7355] font-medium'
                : 'text-[#2D2D2D] hover:bg-[#F5F5F0]'
            }`}
          >
            <svg className="w-4 h-4 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M20.25 14.15v4.25c0 1.094-.787 2.036-1.872 2.18-2.087.277-4.216.42-6.378.42s-4.291-.143-6.378-.42c-1.085-.144-1.872-1.086-1.872-2.18v-4.25m16.5 0a2.18 2.18 0 00.75-1.661V8.706c0-1.081-.768-2.015-1.837-2.175a48.114 48.114 0 00-3.413-.387m4.5 8.006c-.194.165-.42.295-.673.38A23.978 23.978 0 0112 15.75c-2.648 0-5.195-.429-7.577-1.22a2.016 2.016 0 01-.673-.38m0 0A2.18 2.18 0 013 12.489V8.706c0-1.081.768-2.015 1.837-2.175a48.111 48.111 0 013.413-.387m7.5 0V5.25A2.25 2.25 0 0013.5 3h-3a2.25 2.25 0 00-2.25 2.25v.894m7.5 0a48.667 48.667 0 00-7.5 0" />
            </svg>
            {isSidebarOpen && <span className="text-sm">Mes voyages</span>}
          </button>
        </div>

        <nav className="flex-1 px-2 py-2 overflow-y-auto">
          {isSidebarOpen && (
            <p className="px-3 py-1 text-xs font-medium text-[#999] uppercase tracking-wide">Conversations</p>
          )}
          {isSidebarOpen && conversations.length === 0 && (
            <p className="px-3 py-2 text-xs text-[#999]">Aucune conversation pour l'instant.</p>
          )}
          <div className="space-y-1 mt-1">
            {conversations.map((c) => (
              <div
                key={c.thread_id}
                onClick={() => handleSelectConversation(c.thread_id)}
                title={c.titre}
                className={`group flex items-center gap-3 px-3 py-2 rounded-lg transition-all duration-200 cursor-pointer ${
                  activeThreadId === c.thread_id ? 'bg-[#F5F5F0]' : 'hover:bg-[#F5F5F0]'
                }`}
              >
                <svg className="w-5 h-5 flex-shrink-0 text-[#666]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
                </svg>
                {isSidebarOpen && (
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-[#2D2D2D] truncate">{c.titre}</p>
                    {c.updated_at && (
                      <p className="text-xs text-[#999]">{formatConvDate(c.updated_at)}</p>
                    )}
                  </div>
                )}
                {isSidebarOpen && (
                  <button
                    onClick={(e) => handleDeleteConversation(c.thread_id, e)}
                    title="Supprimer la conversation"
                    className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-red-50 text-[#999] hover:text-red-600 transition-all flex-shrink-0"
                  >
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                    </svg>
                  </button>
                )}
              </div>
            ))}
          </div>
        </nav>

        <div className="border-t border-[#E5E5DC]">
          <div className="relative">
            <button
              onClick={() => setShowUserMenu(!showUserMenu)}
              className="w-full p-3 flex items-center gap-3 hover:bg-[#F5F5F0] transition-colors"
            >
              <div className="w-8 h-8 rounded-full bg-gradient-to-br from-[#C4B5A0] to-[#B4A590] flex items-center justify-center flex-shrink-0">
                <svg className="w-4 h-4 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
                </svg>
              </div>
              {isSidebarOpen && (
                <div className="flex-1 text-left min-w-0">
                  <p className="text-sm font-medium text-[#2D2D2D] truncate">{getDisplayName()}</p>
                  <div className="flex items-center gap-1.5 mt-0.5">
                    <div className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${apiStatus === 'online' ? 'bg-green-500' : 'bg-red-400'}`}></div>
                    <span className="text-xs text-[#999]">{apiStatus === 'online' ? 'En ligne' : 'Hors ligne'}</span>
                  </div>
                </div>
              )}
              {isSidebarOpen && (
                <svg className={`w-4 h-4 text-[#999] transition-transform flex-shrink-0 ${showUserMenu ? 'rotate-180' : ''}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 15l7-7 7 7" />
                </svg>
              )}
            </button>

            {showUserMenu && isSidebarOpen && (
              <div className="absolute bottom-full left-0 w-full mb-2 bg-white border border-[#E5E5DC] rounded-lg shadow-lg overflow-hidden z-50">
                <button
                  onClick={() => router.push('/profile')}
                  className="w-full px-4 py-2.5 text-left text-sm text-[#2D2D2D] hover:bg-[#F5F5F0] transition-colors flex items-center gap-2"
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
                  </svg>
                  Mon profil
                </button>
                <button
                  onClick={handleLogout}
                  className="w-full px-4 py-2.5 text-left text-sm text-red-600 hover:bg-red-50 transition-colors flex items-center gap-2 border-t border-[#E5E5DC]"
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1" />
                  </svg>
                  Se déconnecter
                </button>
              </div>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}