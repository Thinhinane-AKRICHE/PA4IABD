export interface Message {
  id: number;
  content: string;
  role: "user" | "assistant";
  timestamp: Date;
  tools_used?: string[];
}

export interface ChatResponse {
  response: string;
  thread_id: string;
  tools_used: string[];
  user_id: number;
}

export interface NewConversationResponse {
  thread_id: string;
  message: string;
}

export interface UserProfile {
  id: number;
  nom: string;
  prenom: string;
  email: string;
  telephone?: string;
  date_naissance?: string;
  langue_preferee: string;
}

export interface FavoriteDestination {
  pays: string;
  ville?: string | null;
  note?: number | null;
  deja_visite?: boolean;
}

export interface BlacklistDestination {
  pays: string;
  ville?: string | null;
  raison?: string | null;
}

export interface TravelProfile {
  user_id: number;
  nom?: string;
  prenom?: string;
  email?: string;
  telephone?: string | null;
  date_naissance?: string | null;
  langue_preferee?: string;
  budget_quotidien_moyen?: number | null;
  devise_preferee?: string;
  style_voyage?: string | null;
  rythme_prefere?: string | null;
  regime_alimentaire?: string[];
  cuisines_preferees?: string[];
  etoiles_min_preferees?: number | null;
  prefere_centre_ville?: boolean;
  modes_transport_preferes?: string[];
  centres_interet?: string[];
  voyage_generalement_avec?: string | null;
  nombre_enfants?: number | null;
  destinations_favorites?: FavoriteDestination[];
  destinations_blacklist?: BlacklistDestination[];
}