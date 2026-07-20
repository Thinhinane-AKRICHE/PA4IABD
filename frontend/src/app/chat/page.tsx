'use client';

import { useState, useRef, useEffect, useMemo, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { TravelBuddyAPI } from '../lib/api';
import type { ChatResponse } from '../lib/types';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import Sidebar from '../components/Sidebar';

interface Message {
  id: number;
  text: string;
  sender: 'user' | 'ai' | 'typing';
  timestamp: Date;
  toolsUsed?: string[];
  askType?: string | null;
}

const TOOL_LOADING_MESSAGES: Record<string, string> = {
  search_destination_info: "Recherche d'informations touristiques...",
  get_weather_info: "Consultation de la météo en temps réel...",
  get_hotels_info: "Recherche d'hôtels disponibles...",
  create_travel_plan: "Création de votre itinéraire personnalisé...",
  get_country_info: "Récupération des informations du pays...",
  generate_pdf_file: "Génération du PDF en cours...",
};

const LOCATION_REGEX = /(près de moi|autour de moi|à proximité|près d'ici|pres de moi|ma position|near me|nearby|around me|close to me)/i;
const PDF_REGEX = /(pdf|fichier|document|export|exporter|t[ée]l[ée]charger|hors connexion|offline|sans internet|coupure internet|[àa] imprimer|version imprimable|version offline|kit urgence|urgence)/i;

const withHardBreaks = (text: string) => text.replace(/(?<!\n)\n(?!\n)/g, '  \n');

const PDF_LINE_REGEX = /PDF g[ée]n[ée]r[ée](?: avec succ[èe]s)?\s*:\s*(\S+)/gi;
const withPdfLinks = (text: string) =>
  text.replace(PDF_LINE_REGEX, (_match, path) => `📄 [Télécharger le PDF](${path})`);

const guessTitleFromItinerary = (text: string): string => {
  const firstLine = text.split('\n').map(l => l.trim()).find(l => l.length > 0) || '';
  const cleaned = firstLine
    .replace(/[#*_>`]/g, '')
    .replace(/^[^\p{L}\p{N}]+/u, '')
    .trim();
  return (cleaned || 'Mon voyage').slice(0, 80);
};

// ═══════════════════════════════════════════
//  CALENDRIER INLINE — affiché sous un message quand ask_type === "date"
// ═══════════════════════════════════════════
const MOIS_FR = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'];
const JOURS_FR = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];

function InlineDatePicker({ onSelect, disabled, showOneWayOption, onOneWay }: {
  onSelect: (label: string) => void;
  disabled?: boolean;
  showOneWayOption?: boolean;
  onOneWay?: () => void;
}) {
  const today = useMemo(() => new Date(new Date().getFullYear(), new Date().getMonth(), new Date().getDate()), []);
  const [viewDate, setViewDate] = useState(new Date(today.getFullYear(), today.getMonth(), 1));
  const [selected, setSelected] = useState<Date | null>(null);

  const daysInMonth = new Date(viewDate.getFullYear(), viewDate.getMonth() + 1, 0).getDate();
  // Index du 1er du mois, lundi = 0
  const firstDayIndex = (new Date(viewDate.getFullYear(), viewDate.getMonth(), 1).getDay() + 6) % 7;

  const cells: (Date | null)[] = [];
  for (let i = 0; i < firstDayIndex; i++) cells.push(null);
  for (let d = 1; d <= daysInMonth; d++) cells.push(new Date(viewDate.getFullYear(), viewDate.getMonth(), d));

  const isPast = (d: Date) => d < today;
  const isToday = (d: Date) => d.getTime() === today.getTime();

  const changeMonth = (delta: number) => {
    setViewDate(new Date(viewDate.getFullYear(), viewDate.getMonth() + delta, 1));
  };

  const formatFr = (d: Date) => `${d.getDate()} ${MOIS_FR[d.getMonth()]} ${d.getFullYear()}`;

  const canGoPrev = viewDate.getFullYear() > today.getFullYear()
    || (viewDate.getFullYear() === today.getFullYear() && viewDate.getMonth() > today.getMonth());

  return (
    <div className="mt-2 bg-white border border-[#E5E5DC] rounded-2xl p-3 w-72 shadow-sm">
      {showOneWayOption && (
        <button
          onClick={() => onOneWay && onOneWay()}
          disabled={disabled}
          className="w-full mb-3 py-2 border border-[#8B7355] text-[#8B7355] rounded-lg text-sm font-medium hover:bg-[#F5F0E8] transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
        >
          ✈️ Aller simple (pas de retour)
        </button>
      )}
      <div className="flex items-center justify-between mb-2">
        <button
          onClick={() => canGoPrev && changeMonth(-1)}
          disabled={!canGoPrev}
          className="p-1 rounded hover:bg-[#F5F5F0] text-[#666] disabled:opacity-30 disabled:cursor-not-allowed"
          title="Mois précédent"
        >
          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
          </svg>
        </button>
        <span className="text-sm font-medium text-[#2D2D2D] capitalize">
          {MOIS_FR[viewDate.getMonth()]} {viewDate.getFullYear()}
        </span>
        <button
          onClick={() => changeMonth(1)}
          className="p-1 rounded hover:bg-[#F5F5F0] text-[#666]"
          title="Mois suivant"
        >
          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
          </svg>
        </button>
      </div>

      <div className="grid grid-cols-7 gap-1 mb-1">
        {JOURS_FR.map((d, i) => (
          <div key={i} className="text-center text-[10px] font-medium text-[#999]">{d}</div>
        ))}
      </div>

      <div className="grid grid-cols-7 gap-1">
        {cells.map((d, i) => {
          if (!d) return <div key={i} />;
          const past = isPast(d);
          const sel = selected && d.toDateString() === selected.toDateString();
          return (
            <button
              key={i}
              disabled={past || disabled}
              onClick={() => setSelected(d)}
              className={`text-xs h-7 rounded-lg transition-colors relative ${
                past
                  ? 'text-[#ccc] cursor-not-allowed'
                  : sel
                    ? 'bg-[#2D2D2D] text-white'
                    : 'text-[#2D2D2D] hover:bg-[#F5F0E8]'
              }`}
            >
              {d.getDate()}
              {isToday(d) && !sel && (
                <span className="absolute bottom-0.5 left-1/2 -translate-x-1/2 w-1 h-1 rounded-full bg-[#8B7355]" />
              )}
            </button>
          );
        })}
      </div>

      <button
        onClick={() => selected && onSelect(formatFr(selected))}
        disabled={!selected || disabled}
        className="mt-3 w-full py-2 bg-[#2D2D2D] text-white rounded-lg text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[#1a1a1a] transition-colors"
      >
        {selected ? `Valider le ${formatFr(selected)}` : 'Choisissez une date'}
      </button>
    </div>
  );
}

// ═══════════════════════════════════════════
//  DÉTECTION DE SECOURS CÔTÉ FRONTEND (ask_type)
// ═══════════════════════════════════════════
// Le backend calcule déjà ask_type et l'envoie dans l'événement "done" du SSE,
// mais tant que lib/api.ts ne le fait pas transiter jusqu'ici, on le redétecte
// nous-mêmes ici avec les mêmes mots-clés, pour que le calendrier fonctionne
// dès maintenant. Si lib/api.ts est mis à jour plus tard, info.ask_type prendra
// le dessus automatiquement (voir l'appel ?? ci-dessous).
// Volontairement TRÈS TOLÉRANT sur la formulation : on vérifie juste la présence
// des mots "date" / "retour" / "aller simple", pas des phrases exactes, pour que
// le widget s'affiche même si le LLM reformule différemment d'un tour à l'autre.
function detectAskTypeClient(text: string, toolsUsed?: string[]): string | null {
  if (toolsUsed && toolsUsed.length > 0) return null;
  if (!text || !text.includes('?')) return null;
  const lower = text.toLowerCase();
  const hasDate = lower.includes('date');
  const hasReturn = lower.includes('retour') || lower.includes('aller simple') || lower.includes('one-way') || lower.includes('one way');
  if (hasDate && hasReturn) return 'return_date';
  if (hasDate) return 'date';
  return null;
}

function ChatInterface() {
  const router = useRouter();
  const searchParams = useSearchParams();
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
  const [conversationsRefresh, setConversationsRefresh] = useState(0);
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);
  const [copiedMessageId, setCopiedMessageId] = useState<number | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [lightboxImage, setLightboxImage] = useState<{ src: string; alt: string } | null>(null);
  const [userLocation, setUserLocation] = useState<{ lat: number; lon: number } | null>(null);
  const [locStatus, setLocStatus] = useState<'idle' | 'asking' | 'granted' | 'denied'>('idle');
  const [selectedProvider, setSelectedProvider] = useState('openai');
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
    a: ({ node, ...props }: any) => {
      const linkClassName = "text-[#8B7355] underline underline-offset-2 hover:text-[#4A3F35] transition-colors";
      return <a className={linkClassName} target="_blank" rel="noopener noreferrer" {...props} />;
    },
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
    // ── Tableaux Markdown stylés (vols, comparatifs, budgets...) ──
    table: ({ node, ...props }: any) => (
      <div className="overflow-x-auto my-3 rounded-xl border border-[#E5E5DC]">
        <table className="w-full text-sm border-collapse" {...props} />
      </div>
    ),
    thead: ({ node, ...props }: any) => (
      <thead className="bg-[#F5F0E8]" {...props} />
    ),
    th: ({ node, ...props }: any) => (
      <th className="text-left font-semibold text-[#2D2D2D] px-3 py-2 border-b border-[#E5E5DC] whitespace-nowrap" {...props} />
    ),
    td: ({ node, ...props }: any) => (
      <td className="px-3 py-2 border-b border-[#F0EFEA] text-[#2D2D2D] align-top" {...props} />
    ),
    tr: ({ node, ...props }: any) => (
      <tr className="even:bg-[#FAF8F5]" {...props} />
    ),
  }), []);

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

  const handleSelectConversation = async (tid: string) => {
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

  useEffect(() => {
    if (hasCheckedAuth.current) return;
    hasCheckedAuth.current = true;

    const token = TravelBuddyAPI.getToken();
    if (!token) console.log('Aucun token trouvé');

    setIsCheckingAuth(false);
    checkApiStatus();

    const tid = searchParams.get('thread');
    if (tid) handleSelectConversation(tid);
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

  const handleSaveVoyage = async (message: Message) => {
    if (savingVoyageId === message.id || savedVoyageIds.has(message.id)) return;

    const suggested = guessTitleFromItinerary(message.text);
    const titre = window.prompt('Titre de ce voyage :', suggested);
    if (!titre) return;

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

  // handleSendMessage accepte maintenant un message optionnel : utilisé par le
  // calendrier inline pour envoyer directement la date choisie sans passer par
  // le champ de saisie.
  const handleSendMessage = async (overrideMessage?: string) => {
    const message = (overrideMessage ?? inputValue).trim();
    if (!message || isLoading) return;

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
        if (!overrideMessage) setInputValue('');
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
    if (!overrideMessage) setInputValue('');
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
        (info: { thread_id: string; tools_used: string[]; ask_type?: string | null }) => {
          if (info.thread_id) setThreadId(info.thread_id);
          // info.ask_type vient du backend (une fois lib/api.ts branché) ; tant que ce
          // n'est pas le cas, on retombe sur la détection de secours côté frontend.
          const resolvedAskType = info.ask_type ?? detectAskTypeClient(acc, info.tools_used);
          if (!started) {
            started = true;
            showFirstChunk(info.tools_used);
            setMessages(prev => prev.map(m => (m.id === aiId ? { ...m, askType: resolvedAskType } : m)));
          } else {
            setMessages(prev => prev.map(m => (m.id === aiId ? { ...m, toolsUsed: info.tools_used, askType: resolvedAskType } : m)));
          }
          setConversationsRefresh(n => n + 1);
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

  const lastMessageId = messages.length ? messages[messages.length - 1].id : null;

  return (
    <div className="flex h-screen bg-[#F5F5F0]">
      <Sidebar
        activeThreadId={threadId}
        onNewConversation={handleNewConversation}
        onSelectConversation={handleSelectConversation}
        refreshSignal={conversationsRefresh}
      />

      <main className="flex-1 flex flex-col min-w-0">
        <div className="md:hidden flex items-center gap-3 p-3 border-b border-[#E5E5DC] bg-white">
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
                          <div className="text-[15px] leading-relaxed break-words prose prose-base max-w-none prose-p:my-2.5 prose-li:my-1 prose-ul:my-1.5 prose-ol:my-1.5 prose-headings:my-3 prose-strong:text-[#2D2D2D] prose-h2:text-lg prose-img:my-0 prose-table:my-0 [&_img]:flex-wrap">
                            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{withPdfLinks(withHardBreaks(message.text))}</ReactMarkdown>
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

                      {/* Calendrier inline : affiché uniquement sous le tout dernier message, tant qu'on n'attend pas déjà une réponse */}
                      {message.sender === 'ai' && message.askType === 'date' && message.id === lastMessageId && (
                        <InlineDatePicker
                          disabled={isLoading}
                          onSelect={(label) => handleSendMessage(label)}
                        />
                      )}
                      {message.sender === 'ai' && message.askType === 'return_date' && message.id === lastMessageId && (
                        <InlineDatePicker
                          disabled={isLoading}
                          showOneWayOption
                          onOneWay={() => handleSendMessage("Aller simple, je n'ai pas besoin de billet retour.")}
                          onSelect={(label) => handleSendMessage(`Date de retour : ${label}`)}
                        />
                      )}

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

        <div className="border-t border-[#E5E5DC] bg-white">
          <div className="max-w-5xl mx-auto px-4 py-4">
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
                onClick={() => handleSendMessage()}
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

export default function ChatPage() {
  return (
    <Suspense fallback={
      <div className="min-h-screen bg-[#F5F5F0] flex items-center justify-center">
        <div className="inline-block animate-spin rounded-full h-10 w-10 border-b-2 border-[#2D2D2D]"></div>
      </div>
    }>
      <ChatInterface />
    </Suspense>
  );
}