'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import ReactMarkdown from 'react-markdown';
import { TravelBuddyAPI } from '../lib/api';

interface Voyage {
  id: number;
  titre: string;
  destination: string;
  jours: number | null;
  budget: string | null;
  interets: string | null;
  itineraire: string;
  statut: string;
  date_debut: string | null;
  date_fin: string | null;
  created_at: string;
}

const STATUT_LABELS: Record<string, { label: string; className: string }> = {
  a_venir: { label: 'À venir', className: 'bg-[#F5F0E8] text-[#8B7355]' },
  en_cours: { label: 'En cours', className: 'bg-green-50 text-green-700' },
  termine: { label: 'Terminé', className: 'bg-[#F5F5F0] text-[#999]' },
};

export default function VoyagesPage() {
  const router = useRouter();
  const [voyages, setVoyages] = useState<Voyage[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);

  useEffect(() => {
    if (!TravelBuddyAPI.isAuthenticated()) {
      router.replace('/login');
      return;
    }
    setIsCheckingAuth(false);
    loadVoyages();
  }, []);

  const loadVoyages = async () => {
    setIsLoading(true);
    try {
      const data = await TravelBuddyAPI.getVoyages();
      setVoyages(data.voyages || []);
    } catch (error) {
      console.error('Erreur chargement voyages:', error);
    } finally {
      setIsLoading(false);
    }
  };

  const handleDelete = async (id: number) => {
    if (!window.confirm('Supprimer ce voyage ? Cette action est définitive.')) return;
    try {
      await TravelBuddyAPI.deleteVoyage(id);
      setVoyages(prev => prev.filter(v => v.id !== id));
    } catch (error) {
      console.error('Erreur suppression voyage:', error);
    }
  };

  const formatDate = (iso: string) =>
    new Date(iso).toLocaleDateString('fr-FR', { day: '2-digit', month: 'long', year: 'numeric' });

  if (isCheckingAuth) {
    return (
      <div className="min-h-screen bg-[#F5F5F0] flex items-center justify-center">
        <div className="inline-block animate-spin rounded-full h-10 w-10 border-b-2 border-[#2D2D2D]"></div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F5F5F0]">
      <div className="max-w-4xl mx-auto px-4 py-10">
        <div className="flex items-center justify-between mb-8 flex-wrap gap-3">
          <div>
            <button
              onClick={() => router.push('/chat')}
              className="text-xs text-[#999] hover:text-[#2D2D2D] mb-2 inline-flex items-center gap-1 transition-colors"
            >
              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
              </svg>
              Retour au chat
            </button>
            <h1 className="text-2xl font-semibold text-[#2D2D2D]">Mes voyages</h1>
            <p className="text-sm text-[#999] mt-1">
              Les itinéraires que vous avez enregistrés depuis le chat.
            </p>
          </div>
          <button
            onClick={() => router.push('/chat')}
            className="px-4 py-2 bg-[#2D2D2D] text-white rounded-lg text-sm hover:bg-[#1a1a1a] transition-colors flex-shrink-0"
          >
            + Nouveau voyage
          </button>
        </div>

        {isLoading ? (
          <div className="flex justify-center py-20">
            <div className="inline-block animate-spin rounded-full h-8 w-8 border-b-2 border-[#2D2D2D]"></div>
          </div>
        ) : voyages.length === 0 ? (
          <div className="bg-white border border-[#E5E5DC] rounded-2xl p-10 text-center">
            <p className="text-[#666] mb-2">Aucun voyage enregistré pour l'instant.</p>
            <p className="text-sm text-[#999]">
              Demandez un itinéraire dans le chat, puis cliquez sur "Enregistrer" sous la réponse de l'IA.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {voyages.map((v) => {
              const statut = STATUT_LABELS[v.statut] || STATUT_LABELS.a_venir;
              const isExpanded = expandedId === v.id;
              return (
                <div key={v.id} className="bg-white border border-[#E5E5DC] rounded-2xl overflow-hidden">
                  <div
                    className="p-4 flex items-center justify-between cursor-pointer hover:bg-[#FAF8F5] transition-colors"
                    onClick={() => setExpandedId(isExpanded ? null : v.id)}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="font-medium text-[#2D2D2D] truncate">{v.titre}</h3>
                        <span className={`text-xs px-2 py-0.5 rounded-full flex-shrink-0 ${statut.className}`}>
                          {statut.label}
                        </span>
                      </div>
                      <p className="text-xs text-[#999] mt-1">
                        {v.destination}
                        {v.jours ? ` · ${v.jours} jour${v.jours > 1 ? 's' : ''}` : ''}
                        {' · enregistré le '}{formatDate(v.created_at)}
                      </p>
                    </div>
                    <div className="flex items-center gap-2 flex-shrink-0">
                      <button
                        onClick={(e) => { e.stopPropagation(); handleDelete(v.id); }}
                        className="p-1.5 text-[#999] hover:text-red-600 hover:bg-red-50 rounded transition-colors"
                        title="Supprimer"
                      >
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                        </svg>
                      </button>
                      <svg
                        className={`w-4 h-4 text-[#999] transition-transform ${isExpanded ? 'rotate-180' : ''}`}
                        fill="none" stroke="currentColor" viewBox="0 0 24 24"
                      >
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                      </svg>
                    </div>
                  </div>
                  {isExpanded && (
                    <div className="px-4 pb-4 pt-0 border-t border-[#E5E5DC]">
                      <div className="text-sm text-[#2D2D2D] prose prose-sm max-w-none mt-3">
                        <ReactMarkdown>{v.itineraire}</ReactMarkdown>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}