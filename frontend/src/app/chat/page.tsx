'use client';

import { useState, useRef, useEffect, useMemo } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { TravelBuddyAPI } from '../lib/api';
import type { ChatResponse } from '../lib/types';
import ReactMarkdown from 'react-markdown';

interface Message {
  id: number;
  text: string;
  sender: 'user' | 'ai' | 'typing';
  timestamp: Date;
  toolsUsed?: string[];
}

interface Conversation {
  thread_id: string;
  titre: string;
  updated_at: string;
}

const TOOL_LOADING_MESSAGES: Record<string, string> = {
  search_destination_info: "Recherche d'informations touristiques...",
  get_weather_info: "Consultation de la météo en temps réel...",
  get_hotels_info: "Recherche d'hôtels disponibles...",
  create_travel_plan: "Création de votre itinéraire personnalisé...",
  get_country_info: "Récupération des informations du pays...",
  generate_pdf_file: "Génération du PDF en cours...",
};

// Détecte une demande de proximité ("près de moi", "autour de moi", etc.)
const LOCATION_REGEX = /(près de moi|autour de moi|à proximité|près d'ici|pres de moi|ma position|near me|nearby|around me|close to me)/i;

// Détecte une demande de PDF / fichier / export (même liste de mots-clés que le backend
// _is_pdf_request, pour que le message de chargement corresponde à ce que fait l'agent)
const PDF_REGEX = /(pdf|fichier|document|export|exporter|t[ée]l[ée]charger|hors connexion|offline|sans internet|coupure internet|[àa] imprimer|version imprimable|version offline|kit urgence|urgence)/i;

const withHardBreaks = (text: string) => text.replace(/(?<!\n)\n(?!\n)/g, '  \n');

// Transforme la ligne de confirmation renvoyée par le tool PDF
// ("PDF généré avec succès : <chemin>") en vrai lien Markdown cliquable,
// pour que le composant `a` (nouvel onglet, style personnalisé) s'applique.
const PDF_LINE_REGEX = /PDF g[ée]n[ée]r[ée](?: avec succ[èe]s)?\s*:\s*(\S+)/gi;
const withPdfLinks = (text: string) =>
  text.replace(PDF_LINE_REGEX, (_match, path) => `📄 [Télécharger le PDF](${path})`);

// Essaie de deviner un titre lisible à partir de la première ligne non vide
// d'un itinéraire généré (retire markdown/emoji), pour pré-remplir le prompt
// de sauvegarde. Simple heuristique, l'utilisateur peut toujours le modifier.
const guessTitleFromItinerary = (text: string): string => {
  const firstLine = text.split('\n').map(l => l.trim()).find(l => l.length > 0) || '';
  const cleaned = firstLine
    .replace(/[#*_>`]/g, '')
    .replace(/^[^\p{L}\p{N}]+/u, '') // enlève emoji/symboles en début de ligne
    .trim();
  return (cleaned || 'Mon voyage').slice(0, 80);
};

export default function ChatInterface() {
  const router = useRouter();
  const pathname = usePathname();
  const [messages, setMessages] = useState<Message[]>([
    {
      id: 1,
      text: "Bonjour ! Je suis votre assistant voyage intelligent. Comment puis-je vous aider aujourd'hui ?",
      sender: 'ai',
      timestamp: new Date()
    }
  ]);
  const [inputValue, setInputValue] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [loadingMessage, setLoadingMessage] = useState("Réflexion en cours...");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [user, setUser] = useState<any>(null);
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);
  const [showUserMenu, setShowUserMenu] = useState(false);
  const [copiedMessageId, setCopiedMessageId] = useState<number | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [lightboxImage, setLightboxImage] = useState<{ src: string; alt: string } | null>(null);
  // Position de l'utilisateur (null = non partagée)
  const [userLocation, setUserLocation] = useState<{ lat: number; lon: number } | null>(null);
  const [locStatus, setLocStatus] = useState<'idle' | 'asking' | 'granted' | 'denied'>('idle');
  const [selectedProvider, setSelectedProvider] = useState('openai');
  // Sauvegarde de voyages : id du message en cours d'enregistrement, et set des messages déjà enregistrés
  const [savingVoyageId, setSavingVoyageId] = useState<number | null>(null);
  const [savedVoyageIds, setSavedVoyageIds] = useState<Set<number>>(new Set());
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const hasCheckedAuth = useRef(false);

  const markdownComponents = useMemo(() => ({
    h3: ({ node, ...props }: any) => (
      <h3 className="text-lg font-semibold text-[#2D2D2D] mt-5 mb-2 first:mt-0" {...props} />
    ),
    strong: ({ node, ...props }: any) => (
      <strong className="text-[#2D2D2D] font-semibold" {...props} />
    ),
    a: ({ node, ...props }: any) => (
      <a
        className="text-[#8B7355] underline underline-offset-2 hover:text-[#4A3F35] transition-colors"
        target="_blank"
        rel="noopener noreferrer"
        {...props}
      />
    ),
    img: ({ node, ...props }: any) => (
      <button
        type="button"
        onClick={() => setLightboxImage({ src: props.src, alt: props.alt || '' })}
        className="inline-block align-top p-0 m-0 border-0 bg-transparent cursor-zoom-in group"
        title="Agrandir la photo"
      >
        <img
          {...props}
          alt={props.alt || ''}
          loading="lazy"
          className="h-44 w-64 sm:h-52 sm:w-72 object-cover rounded-xl border border-[#E5E5DC] shadow-sm mr-3 mb-3 group-hover:opacity-90 group-hover:scale-[1.02] transition-all duration-200"
        />
      </button>
    ),
  }), []);

  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 768) setIsSidebarOpen(false);
    };
    handleResize();
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  useEffect(() => {
    if (!lightboxImage) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightboxImage(null);
    };
    window.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = '';
    };
  }, [lightboxImage]);

  // ── Demande de position au navigateur (Promise pour pouvoir l'attendre) ──
  const requestLocation = (): Promise<{ lat: number; lon: number } | null> =>
    new Promise((resolve) => {
      if (typeof navigator === 'undefined' || !navigator.geolocation) {
        setLocStatus('denied');
        resolve(null);
        return;
      }
      setLocStatus('asking');
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const coords = { lat: pos.coords.latitude, lon: pos.coords.longitude };
          setUserLocation(coords);
          setLocStatus('granted');
          resolve(coords);
        },
        () => {
          setLocStatus('denied');
          resolve(null);
        },
        { enableHighAccuracy: true, timeout: 8000 }
      );
    });

  const toggleLocation = async () => {
    if (userLocation) {
      setUserLocation(null);
      setLocStatus('idle');
      return;
    }
    await requestLocation();
  };

  const loadConversations = async () => {
    try {
      const data = await TravelBuddyAPI.getConversations();
      setConversations(data.conversations || []);
    } catch (error) {
      console.error('Erreur chargement des conversations:', error);
    }
  };

  useEffect(() => {
    if (hasCheckedAuth.current) return;
    hasCheckedAuth.current = true;

    const token = TravelBuddyAPI.getToken();
    const savedUser = TravelBuddyAPI.getUser();

    if (!token) console.log('Aucun token trouvé');
    if (savedUser) setUser(savedUser);

    setIsCheckingAuth(false);
    checkApiStatus();
    loadConversations();
  }, []);

  const checkApiStatus = async () => {
    const status = await TravelBuddyAPI.healthCheck();
    setApiStatus(status.status);
    if (status.status === 'offline') {
      setConnectionError("Le serveur est actuellement indisponible. Vérifiez que le backend est démarré.");
    } else {
      setConnectionError(null);
    }
  };

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => { scrollToBottom(); }, [messages]);

  useEffect(() => {
    if (!isLoading) return;
    const loadingMessages = [
      "Réflexion en cours...",
      "Analyse de votre question...",
      "Recherche des meilleures informations...",
      "Préparation de la réponse...",
    ];
    let index = 0;
    const interval = setInterval(() => {
      index = (index + 1) % loadingMessages.length;
      setLoadingMessage(loadingMessages[index]);
    }, 2500);
    return () => clearInterval(interval);
  }, [isLoading]);

  const handleCopyMessage = async (messageId: number, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedMessageId(messageId);
      setTimeout(() => setCopiedMessageId(null), 2000);
    } catch (err) {
      console.error('Erreur copie:', err);
    }
  };

  // ── Enregistre un itinéraire généré dans "Mes voyages" ──
  const handleSaveVoyage = async (message: Message) => {
    if (savingVoyageId === message.id || savedVoyageIds.has(message.id)) return;

    const suggested = guessTitleFromItinerary(message.text);
    const titre = window.prompt('Titre de ce voyage :', suggested);
    if (!titre) return; // annulé

    setSavingVoyageId(message.id);
    try {
      await TravelBuddyAPI.createVoyage({
        titre,
        destination: titre,
        itineraire: message.text,
      });
      setSavedVoyageIds(prev => new Set(prev).add(message.id));
    } catch (error) {
      console.error('Erreur sauvegarde voyage:', error);
      window.alert("Impossible d'enregistrer ce voyage pour le moment. Réessayez.");
    } finally {
      setSavingVoyageId(null);
    }
  };

  const handleSelectConversation = async (tid: string) => {
    if (window.innerWidth < 768) setIsSidebarOpen(false);
    setIsLoading(true);
    try {
      const data = await TravelBuddyAPI.getConversationHistory(tid);
      const loaded: Message[] = (data.messages || []).map((m: any, i: number) => ({
        id: Date.now() + i,
        text: m.content,
        sender: m.role === 'user' ? 'user' : 'ai',
        timestamp: m.timestamp ? new Date(m.timestamp) : new Date(),
        toolsUsed: m.tools_used,
      }));
      setMessages(loaded.length ? loaded : [{
        id: Date.now(),
        text: "Cette conversation est vide.",
        sender: 'ai',
        timestamp: new Date()
      }]);
      setThreadId(tid);
    } catch (error) {
      console.error('Erreur chargement conversation:', error);
    } finally {
      setIsLoading(false);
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
      if (threadId === tid) {
        setThreadId(null);
        setMessages([{
          id: Date.now(),
          text: "Conversation supprimée. Démarrez-en une nouvelle !",
          sender: 'ai',
          timestamp: new Date(),
        }]);
      }
    } catch (error) {
      console.error('Erreur suppression conversation:', error);
    }
  };

  const goTo = (path: string) => {
    if (window.innerWidth < 768) setIsSidebarOpen(false);
    router.push(path);
  };

  // ============================================================
  //  ENVOI D'UN MESSAGE — version STREAMING
  // ============================================================
  const handleSendMessage = async () => {
    const message = inputValue.trim();
    if (!message || isLoading) return;

    if (window.innerWidth < 768) setIsSidebarOpen(false);

    // ── Position : si le message évoque la proximité et qu'on ne l'a pas,
    //    on la demande au navigateur avant d'envoyer. ──
    let coords = userLocation;
    if (LOCATION_REGEX.test(message) && !coords) {
      coords = await requestLocation();
      if (!coords) {
        setMessages(prev => [...prev,
          { id: Date.now(), text: message, sender: 'user', timestamp: new Date() },
          {
            id: Date.now() + 1,
            text: "Je n'ai pas pu accéder à votre position (autorisation refusée ou indisponible). "
              + "Réessayez via le bouton 📍, ou précisez une ville/quartier dans votre message.",
            sender: 'ai',
            timestamp: new Date(),
          },
        ]);
        setInputValue('');
        return;
      }
    }

    const userMessage: Message = {
      id: Date.now(),
      text: message,
      sender: 'user',
      timestamp: new Date()
    };

    setMessages(prev => [...prev, userMessage]);
    setInputValue('');
    setIsLoading(true);
    setConnectionError(null);

    const lowerMsg = message.toLowerCase();
    if (PDF_REGEX.test(lowerMsg)) {
      setLoadingMessage(TOOL_LOADING_MESSAGES.generate_pdf_file);
    } else if (lowerMsg.includes('hôtel') || lowerMsg.includes('hotel') || lowerMsg.includes('hébergement') || lowerMsg.includes('dormir')) {
      setLoadingMessage(TOOL_LOADING_MESSAGES.get_hotels_info);
    } else if (lowerMsg.includes('météo') || lowerMsg.includes('meteo') || lowerMsg.includes('temps') || lowerMsg.includes('climat')) {
      setLoadingMessage(TOOL_LOADING_MESSAGES.get_weather_info);
    } else if (lowerMsg.includes('budget') || lowerMsg.includes('coûte') || lowerMsg.includes('coute') || lowerMsg.includes('prix')) {
      setLoadingMessage("Calcul du budget en cours...");
    } else if (lowerMsg.includes('vol') || lowerMsg.includes('avion')) {
      setLoadingMessage("Recherche des vols...");
    } else if (lowerMsg.includes('restaurant') || lowerMsg.includes('manger')) {
      setLoadingMessage("Recherche des restaurants...");
    } else if (lowerMsg.includes('itinéraire') || lowerMsg.includes('programme') || lowerMsg.includes('organise') || lowerMsg.includes('jours')) {
      setLoadingMessage(TOOL_LOADING_MESSAGES.create_travel_plan);
    } else if (lowerMsg.includes('pays') || lowerMsg.includes('capital') || lowerMsg.includes('monnaie')) {
      setLoadingMessage(TOOL_LOADING_MESSAGES.get_country_info);
    } else {
      setLoadingMessage("Réflexion en cours...");
    }

    const typingId = Date.now() + 1;
    setMessages(prev => [...prev, {
      id: typingId, text: '', sender: 'typing', timestamp: new Date()
    }]);

    const aiId = Date.now() + 2;
    let started = false;
    let acc = '';

    const showFirstChunk = (toolsUsed?: string[]) => {
      setMessages(prev => {
        const filtered = prev.filter(m => m.id !== typingId);
        return [...filtered, {
          id: aiId,
          text: acc || '...',
          sender: 'ai',
          timestamp: new Date(),
          ...(toolsUsed ? { toolsUsed } : {}),
        }];
      });
    };

    try {
      await TravelBuddyAPI.chatStream(
        message,
        threadId,
        (tok: string) => {
          acc += tok;
          if (!started) {
            started = true;
            showFirstChunk();
          } else {
            setMessages(prev => prev.map(m => (m.id === aiId ? { ...m, text: acc } : m)));
          }
        },
        (info: { thread_id: string; tools_used: string[] }) => {
          if (info.thread_id) setThreadId(info.thread_id);
          if (!started) {
            started = true;
            showFirstChunk(info.tools_used);
          } else {
            setMessages(prev => prev.map(m => (m.id === aiId ? { ...m, toolsUsed: info.tools_used } : m)));
          }
          loadConversations();
        },
        (detail: string) => { throw new Error(detail); },
        selectedProvider,
        coords
      );
    } catch (error: any) {
      console.error('Erreur:', error);
      let errorMessage = "Désolé, une erreur est survenue. Veuillez réessayer.";

      if (error.message?.includes('Failed to fetch') || error.message?.includes('NetworkError')) {
        errorMessage = "Impossible de contacter le serveur. Vérifiez votre connexion et que le backend est démarré.";
        setConnectionError("Connexion au serveur perdue");
        setApiStatus('offline');
      } else if (error.message?.includes('401') || error.message?.includes('expirée')) {
        errorMessage = "Votre session a expiré. Veuillez vous reconnecter.";
      } else if (error.message?.includes('500')) {
        errorMessage = "Le serveur a rencontré une erreur interne.";
      } else if (error.message) {
        errorMessage = `Erreur : ${error.message}`;
      }

      setMessages(prev => {
        const filtered = prev.filter(m => m.id !== typingId && m.id !== aiId);
        return [...filtered, {
          id: Date.now() + 3,
          text: errorMessage,
          sender: 'ai',
          timestamp: new Date()
        }];
      });
    } finally {
      setIsLoading(false);
    }
  };

  const handleNewConversation = async () => {
    try {
      const result = await TravelBuddyAPI.newConversation();
      setThreadId(result.thread_id);
      setMessages([{
        id: Date.now(),
        text: "Nouvelle conversation démarrée ! Comment puis-je vous aider ?",
        sender: 'ai',
        timestamp: new Date()
      }]);
    } catch (error) {
      console.error('Erreur lors de la création de conversation:', error);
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

  const formatTime = (date: Date) => {
    return new Date(date).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  };

  if (isCheckingAuth) {
    return (
      <div className="min-h-screen bg-[#F5F5F0] flex items-center justify-center">
        <div className="text-center">
          <div className="inline-block animate-spin rounded-full h-12 w-12 border-b-2 border-[#2D2D2D]"></div>
          <p className="mt-4 text-[#666]">Vérification...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-screen bg-[#F5F5F0]">
      {isSidebarOpen && (
        <div
          className="fixed inset-0 bg-black/30 z-40 md:hidden"
          onClick={() => setIsSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside className={`
        ${isSidebarOpen ? 'w-64 translate-x-0' : 'w-0 -translate-x-full md:w-16 md:translate-x-0'}
        fixed md:relative z-50 h-full
        bg-white border-r border-[#E5E5DC] transition-all duration-300 flex flex-col overflow-hidden
      `}>
        {/* Header : logo + bouton de repli (remonté en haut) */}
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

        {/* Navigation principale : Tableau de bord (suggestions IA) + Mes voyages */}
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
                  threadId === c.thread_id ? 'bg-[#F5F5F0]' : 'hover:bg-[#F5F5F0]'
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

      {/* Main Chat Area */}
      <main className="flex-1 flex flex-col min-w-0" onClick={() => setShowUserMenu(false)}>
        <div className="md:hidden flex items-center gap-3 p-3 border-b border-[#E5E5DC] bg-white">
          <button
            onClick={() => setIsSidebarOpen(true)}
            className="p-2 hover:bg-[#F5F5F0] rounded-lg"
          >
            <svg className="w-5 h-5 text-[#666]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
          <h1 className="font-semibold text-[#2D2D2D] text-sm">TravelBuddy</h1>
        </div>

        {connectionError && (
          <div className="bg-red-50 border-b border-red-200 px-4 py-2 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <svg className="w-4 h-4 text-red-500 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-2.5L13.732 4c-.77-.833-1.964-.833-2.732 0L4.082 16.5c-.77.833.192 2.5 1.732 2.5z" />
              </svg>
              <span className="text-sm text-red-700">{connectionError}</span>
            </div>
            <button
              onClick={checkApiStatus}
              className="text-sm text-red-600 hover:text-red-800 font-medium"
            >
              Réessayer
            </button>
          </div>
        )}

        <div className="flex-1 overflow-y-auto">
          <div className="max-w-5xl mx-auto px-4 py-8 space-y-6">
            {messages.map((message) => (
              <div
                key={message.id}
                className={`flex ${message.sender === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {message.sender === 'typing' ? (
                  <div className="flex items-start gap-3">
                    <div className="w-8 h-8 rounded-full bg-gradient-to-br from-[#D4C5B0] to-[#C4B5A0] flex items-center justify-center flex-shrink-0">
                      <svg className="w-4 h-4 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
                      </svg>
                    </div>
                    <div className="px-4 py-3 bg-white rounded-2xl border border-[#E5E5DC]">
                      <div className="flex items-center gap-3">
                        <div className="flex gap-1">
                          <span className="w-2 h-2 bg-[#C4B5A0] rounded-full animate-bounce"></span>
                          <span className="w-2 h-2 bg-[#C4B5A0] rounded-full animate-bounce" style={{ animationDelay: '0.2s' }}></span>
                          <span className="w-2 h-2 bg-[#C4B5A0] rounded-full animate-bounce" style={{ animationDelay: '0.4s' }}></span>
                        </div>
                        <span className="text-xs text-[#999] animate-pulse">{loadingMessage}</span>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className={`max-w-[85%] ${message.sender === 'user' ? '' : 'flex gap-3'}`}>
                    {message.sender === 'ai' && (
                      <div className="w-8 h-8 rounded-full bg-gradient-to-br from-[#D4C5B0] to-[#C4B5A0] flex items-center justify-center flex-shrink-0 mt-1">
                        <svg className="w-4 h-4 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
                        </svg>
                      </div>
                    )}

                    <div className="flex-1 min-w-0">
                      <div className={`px-4 py-3 rounded-2xl ${
                        message.sender === 'user'
                          ? 'bg-[#2D2D2D] text-white'
                          : 'bg-white border border-[#E5E5DC] text-[#2D2D2D]'
                      }`}>
                        {message.sender === 'ai' ? (
                          <div className="text-[15px] leading-relaxed break-words prose prose-base max-w-none prose-p:my-2.5 prose-li:my-1 prose-ul:my-1.5 prose-ol:my-1.5 prose-headings:my-3 prose-strong:text-[#2D2D2D] prose-h2:text-lg prose-img:my-0 [&_img]:flex-wrap">
                            <ReactMarkdown components={markdownComponents}>{withPdfLinks(withHardBreaks(message.text))}</ReactMarkdown>
                          </div>
                        ) : (
                          <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">
                            {message.text}
                          </p>
                        )}

                        {message.sender === 'ai' && (
                          <div className="mt-3 pt-3 border-t border-[#E5E5DC] flex items-center justify-between flex-wrap gap-2">
                            <div className="flex flex-wrap gap-2">
                              {message.toolsUsed && message.toolsUsed.length > 0 && message.toolsUsed.map((toolName, i) => (
                                <span key={i} className="inline-flex items-center gap-1.5 px-2.5 py-1 bg-[#F5F5F0] rounded-full text-xs text-[#666]">
                                  <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
                                  </svg>
                                  {toolName}
                                </span>
                              ))}
                            </div>
                            <div className="flex items-center gap-2">
                              {message.toolsUsed?.includes('create_travel_plan') && (
                                <button
                                  onClick={() => handleSaveVoyage(message)}
                                  disabled={savingVoyageId === message.id || savedVoyageIds.has(message.id)}
                                  className={`inline-flex items-center gap-1 px-2 py-1 text-xs rounded transition-colors disabled:cursor-default ${
                                    savedVoyageIds.has(message.id)
                                      ? 'text-green-600'
                                      : 'text-[#999] hover:text-[#8B7355] hover:bg-[#F5F0E8]'
                                  }`}
                                  title="Enregistrer ce voyage dans Mes voyages"
                                >
                                  {savedVoyageIds.has(message.id) ? (
                                    <>
                                      <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                                      </svg>
                                      Enregistré
                                    </>
                                  ) : savingVoyageId === message.id ? (
                                    <>
                                      <svg className="w-3.5 h-3.5 animate-spin" fill="none" viewBox="0 0 24 24">
                                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                                      </svg>
                                      Enregistrement...
                                    </>
                                  ) : (
                                    <>
                                      <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17.593 3.322c1.1.128 1.907 1.077 1.907 2.185V21L12 17.25 4.5 21V5.507c0-1.108.806-2.057 1.907-2.185a48.507 48.507 0 0111.186 0z" />
                                      </svg>
                                      Enregistrer
                                    </>
                                  )}
                                </button>
                              )}
                              <button
                                onClick={() => handleCopyMessage(message.id, message.text)}
                                className="inline-flex items-center gap-1 px-2 py-1 text-xs text-[#999] hover:text-[#2D2D2D] hover:bg-[#F5F5F0] rounded transition-colors"
                                title="Copier la réponse"
                              >
                                {copiedMessageId === message.id ? (
                                  <>
                                    <svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                                    </svg>
                                    <span className="text-green-500">Copié</span>
                                  </>
                                ) : (
                                  <>
                                    <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
                                    </svg>
                                    Copier
                                  </>
                                )}
                              </button>
                            </div>
                          </div>
                        )}
                      </div>

                      <div className={`mt-1.5 px-1 flex items-center gap-2 ${message.sender === 'user' ? 'justify-end' : 'justify-start'}`}>
                        {message.sender === 'ai' && (
                          <span className="text-xs text-[#999]">{formatTime(message.timestamp)}</span>
                        )}
                        {message.sender === 'user' && (
                          <>
                            <span className="text-xs text-[#999]">{formatTime(message.timestamp)}</span>
                            <div className="w-5 h-5 rounded-full bg-gradient-to-br from-[#B4A590] to-[#A49580] flex items-center justify-center">
                              <svg className="w-3 h-3 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
                              </svg>
                            </div>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>
        </div>

        {/* Input Area */}
        <div className="border-t border-[#E5E5DC] bg-white">
          <div className="max-w-5xl mx-auto px-4 py-4">
            {/* Ligne d'options : modèle + position */}
            <div className="flex items-center gap-2 mb-2 flex-wrap">
              <svg className="w-3.5 h-3.5 text-[#999]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
              </svg>
              <span className="text-xs text-[#999]">Modèle :</span>
              <select
                value={selectedProvider}
                onChange={(e) => setSelectedProvider(e.target.value)}
                disabled={isLoading}
                className="text-xs border border-[#E5E5DC] rounded-lg px-2 py-1 bg-white text-[#2D2D2D] focus:outline-none focus:border-[#C4B5A0] disabled:opacity-50 cursor-pointer"
                title="Choisir le modèle d'IA"
              >
                <option value="openai">OpenAI (GPT)</option>
                <option value="mistral">Mistral</option>
              </select>

              {/* Bouton de partage de position */}
              <button
                onClick={toggleLocation}
                disabled={isLoading || locStatus === 'asking'}
                className={`inline-flex items-center gap-1.5 text-xs border rounded-lg px-2.5 py-1 transition-colors disabled:opacity-50 ${
                  userLocation
                    ? 'border-[#8B7355] bg-[#F5F0E8] text-[#8B7355]'
                    : 'border-[#E5E5DC] bg-white text-[#999] hover:text-[#2D2D2D] hover:border-[#C4B5A0]'
                }`}
                title={userLocation ? 'Position partagée — cliquer pour arrêter' : 'Partager ma position'}
              >
                <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z" />
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 11a3 3 0 11-6 0 3 3 0 016 0z" />
                </svg>
                {locStatus === 'asking'
                  ? 'Localisation...'
                  : userLocation
                    ? 'Position partagée'
                    : 'Partager ma position'}
              </button>
              {locStatus === 'denied' && (
                <span className="text-xs text-red-400">Position indisponible</span>
              )}
            </div>

            <div className="relative flex items-end gap-2 bg-white border border-[#E5E5DC] rounded-2xl p-2 focus-within:border-[#C4B5A0] transition-colors shadow-sm">
              <textarea
                ref={inputRef}
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !isLoading) {
                    e.preventDefault();
                    handleSendMessage();
                  }
                }}
                placeholder="Posez votre question sur vos prochains voyages..."
                disabled={isLoading}
                rows={1}
                className="flex-1 px-3 py-2.5 bg-transparent resize-none focus:outline-none text-[#2D2D2D] text-sm placeholder-[#999] disabled:opacity-50 max-h-32"
                style={{ minHeight: '40px', maxHeight: '128px' }}
                onInput={(e) => {
                  const target = e.target as HTMLTextAreaElement;
                  target.style.height = 'auto';
                  target.style.height = Math.min(target.scrollHeight, 128) + 'px';
                }}
              />

              <button
                onClick={handleSendMessage}
                disabled={isLoading || !inputValue.trim()}
                className="p-2.5 bg-[#2D2D2D] text-white rounded-xl hover:bg-[#1a1a1a] disabled:opacity-50 disabled:cursor-not-allowed transition-all flex-shrink-0 shadow-sm hover:shadow-md"
                title="Envoyer"
              >
                {isLoading ? (
                  <svg className="animate-spin h-4 w-4" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                  </svg>
                ) : (
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8" />
                  </svg>
                )}
              </button>
            </div>
          </div>
        </div>
      </main>

      {/* LIGHTBOX */}
      {lightboxImage && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
          onClick={() => setLightboxImage(null)}
          role="dialog"
          aria-modal="true"
        >
          <div
            className="relative max-w-4xl max-h-[90vh] flex flex-col items-center"
            onClick={(e) => e.stopPropagation()}
          >
            <img
              src={lightboxImage.src}
              alt={lightboxImage.alt}
              className="max-w-full max-h-[82vh] object-contain rounded-xl shadow-2xl"
            />
            <div className="mt-3 flex items-center gap-4">
              {lightboxImage.alt && (
                <span className="text-sm text-white/80 truncate max-w-xs">{lightboxImage.alt}</span>
              )}
              <a
                href={lightboxImage.src}
                target="_blank"
                rel="noopener noreferrer"
                className="text-sm text-white/70 hover:text-white underline underline-offset-2 transition-colors"
              >
                Ouvrir l'original
              </a>
            </div>
            <button
              onClick={() => setLightboxImage(null)}
              className="absolute -top-3 -right-3 w-9 h-9 flex items-center justify-center bg-white text-[#2D2D2D] rounded-full shadow-lg hover:bg-[#F5F5F0] transition-colors"
              title="Fermer (Échap)"
              aria-label="Fermer"
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}