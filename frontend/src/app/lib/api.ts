/**
 * Client API pour Travel Buddy
 * Gère l'authentification JWT et les appels au backend FastAPI
 */

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const API_PREFIX = "/api";

interface LoginResponse {
  access_token: string;
  token_type: string;
  user_id: number;
  email: string;
  nom: string;
}

interface RegisterData {
  nom: string;
  prenom: string;
  email: string;
  password: string;
  telephone?: string;
  date_naissance?: string;
  nationalite?: string;
}

interface ChatResponse {
  response: string;
  thread_id: string;
  tools_used: string[];
  user_id: number;
}

interface NewConversationResponse {
  thread_id: string;
  message: string;
}

export class TravelBuddyAPI {
  // ============================================
  // TOKEN MANAGEMENT
  // ============================================

  static getToken(): string | null {
    if (typeof window === "undefined") return null;
    return localStorage.getItem("tb_token");
  }

  static setToken(token: string): void {
    if (typeof window === "undefined") return;
    localStorage.setItem("tb_token", token);
  }

  static removeToken(): void {
    if (typeof window === "undefined") return;
    localStorage.removeItem("tb_token");
    localStorage.removeItem("tb_user");
  }

  static isAuthenticated(): boolean {
    return !!this.getToken();
  }

  static getUser(): LoginResponse | null {
    if (typeof window === "undefined") return null;
    const user = localStorage.getItem("tb_user");
    return user ? JSON.parse(user) : null;
  }

  // ============================================
  // HTTP HELPERS
  // ============================================

  private static async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<T> {
    const url = `${API_BASE_URL}${API_PREFIX}${endpoint}`;
    const token = this.getToken();

    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      ...(options.headers as Record<string, string>),
    };

    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }

    const response = await fetch(url, {
      ...options,
      headers,
    });

    if (response.status === 401) {
      this.removeToken();
      if (typeof window !== "undefined") {
        window.location.replace("/login");
      }
      throw new Error("Session expirée, veuillez vous reconnecter");
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(
        error.detail || `Erreur ${response.status}: ${response.statusText}`
      );
    }

    return response.json();
  }

  // ============================================
  // AUTH
  // ============================================

  static async login(email: string, password: string): Promise<LoginResponse> {
    const result = await this.request<LoginResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });

    this.setToken(result.access_token);
    localStorage.setItem("tb_user", JSON.stringify(result));

    return result;
  }

  static async register(data: RegisterData): Promise<LoginResponse> {
    const result = await this.request<LoginResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(data),
    });

    this.setToken(result.access_token);
    localStorage.setItem("tb_user", JSON.stringify(result));

    return result;
  }

  static async logout(): Promise<void> {
    try {
      await this.request("/auth/logout", { method: "POST" });
    } catch {
      // Même si l'appel échoue, on supprime le token local
    }
    this.removeToken();
  }

  static async getMe(): Promise<any> {
    return this.request("/auth/me");
  }

  // ============================================
  // HEALTH CHECK
  // ============================================

  static async healthCheck(): Promise<{ status: "online" | "offline" }> {
    try {
      const response = await fetch(`${API_BASE_URL}${API_PREFIX}/health`);
      if (response.ok) return { status: "online" };
      return { status: "offline" };
    } catch {
      return { status: "offline" };
    }
  }

  // ============================================
  // CHAT
  // ============================================

  static async chat(
    message: string,
    threadId?: string | null,
    provider?: string | null
  ): Promise<ChatResponse> {
    return this.request<ChatResponse>("/chat/", {
      method: "POST",
      body: JSON.stringify({
        message,
        thread_id: threadId || null,
        provider: provider || null,
      }),
    });
  }

  /**
   * Version STREAMING du chat : lit la réponse token par token (SSE).
   * Appelle onToken(texte) pour chaque morceau, onDone(info) à la fin,
   * onError(detail) en cas d'erreur côté serveur.
   * provider (optionnel) : "openai" ou "mistral" (défaut côté backend : openai).
   */
  static async chatStream(
    message: string,
    threadId: string | null | undefined,
    onToken: (text: string) => void,
    onDone: (info: { thread_id: string; tools_used: string[] }) => void,
    onError: (detail: string) => void,
    provider?: string | null,
    coords?: { lat: number; lon: number } | null
  ): Promise<void> {
    const url = `${API_BASE_URL}${API_PREFIX}/chat/stream`;
    const token = this.getToken();

    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }

    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify({
        message,
        thread_id: threadId || null,
        provider: provider || null,
        lat: coords?.lat ?? null,
        lon: coords?.lon ?? null,
      }),
    });

    if (response.status === 401) {
      this.removeToken();
      if (typeof window !== "undefined") {
        window.location.replace("/login");
      }
      throw new Error("Session expirée, veuillez vous reconnecter");
    }

    if (!response.ok || !response.body) {
      const error = await response.json().catch(() => ({}));
      throw new Error(
        error.detail || `Erreur ${response.status}: ${response.statusText}`
      );
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // Les événements SSE sont séparés par une ligne vide
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || ""; // garde le morceau incomplet pour le prochain tour

      for (const part of parts) {
        const line = part.trim();
        if (!line.startsWith("data:")) continue;

        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;

        let ev: any;
        try {
          ev = JSON.parse(jsonStr);
        } catch {
          continue;
        }

        if (ev.type === "token") {
          onToken(ev.content || "");
        } else if (ev.type === "done") {
          onDone({
            thread_id: ev.thread_id,
            tools_used: ev.tools_used || [],
          });
        } else if (ev.type === "error") {
          onError(ev.detail || "Erreur côté serveur");
        }
      }
    }
  }

  static async newConversation(): Promise<NewConversationResponse> {
    return this.request<NewConversationResponse>("/chat/new", {
      method: "POST",
    });
  }

  static async getConversationHistory(threadId: string): Promise<any> {
    return this.request(`/chat/history/${threadId}`);
  }

  static async getConversations(): Promise<any> {
    return this.request(`/chat/conversations`);
  }

  static async deleteConversation(threadId: string): Promise<any> {
    return this.request(`/chat/conversations/${threadId}`, { method: "DELETE" });
  }

  // ============================================
  // PROFILE
  // ============================================

  static async getProfile(userId: number): Promise<any> {
    return this.request(`/profile/${userId}`);
  }

  static async updateProfile(userId: number, data: any): Promise<any> {
    return this.request(`/profile/${userId}`, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  // ============================================
  // VOYAGES
  // ============================================
  // NOTE : les URL de liste et de création se terminent par "/"
  // car le backend les déclare avec @router.get("/") et @router.post("/")
  // (préfixe /voyages). Le slash final évite une redirection 307 qui
  // ferait perdre l'en-tête Authorization (le token JWT).

  /** Récupère tous les voyages de l'utilisateur connecté. Retourne { voyages: [...] } */
  static async getVoyages(): Promise<any> {
    return this.request(`/voyages/`);
  }

  /** Récupère un voyage précis par son id. */
  static async getVoyage(voyageId: number): Promise<any> {
    return this.request(`/voyages/${voyageId}`);
  }

  /**
   * Enregistre un nouveau voyage.
   * data doit contenir : titre, destination, itineraire (obligatoires côté backend)
   * et éventuellement : jours, budget, interets, date_debut, date_fin.
   */
  static async createVoyage(data: any): Promise<any> {
    return this.request(`/voyages/`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  /** Met à jour un voyage existant (ex : changer le statut). */
  static async updateVoyage(voyageId: number, data: any): Promise<any> {
    return this.request(`/voyages/${voyageId}`, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  /** Supprime un voyage. */
  static async deleteVoyage(voyageId: number): Promise<any> {
    return this.request(`/voyages/${voyageId}`, { method: "DELETE" });
  }
}