import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  clearStoredToken,
  getCurrentSession,
  sendChatMessage,
} from '../api/client'
import { useNavigate } from 'react-router-dom'
import styles from './Home.module.css'

export default function Home() {
  const navigate = useNavigate()
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [input, setInput] = useState('')
  const [messages, setMessages] = useState<
    Array<{ role: 'user' | 'jarvis'; content: string }>
  >([])
  const [status, setStatus] = useState('Ready')
  const [listening, setListening] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [error, setError] = useState('')
  const chunksRef = useRef<BlobPart[]>([])
  const speechRecognitionRef = useRef<any>(null)

  function handleLogout() {
    clearStoredToken()
    navigate('/signin')
  }

  useEffect(() => {
    getCurrentSession()
      .then((session) => {
        setConversationId(session.id)
        if (Array.isArray(session.messages)) {
          setMessages(
            session.messages.map((message: { role: 'user' | 'jarvis'; content: string }) => ({
              role: message.role,
              content: message.content,
            })),
          )
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load session'))
  }, [])

  useEffect(() => {
    const recognitionCtor =
      (window as Window & { SpeechRecognition?: any; webkitSpeechRecognition?: any })
        .SpeechRecognition ||
      (window as Window & { SpeechRecognition?: any; webkitSpeechRecognition?: any })
        .webkitSpeechRecognition
    if (!recognitionCtor) return
    const recognition = new recognitionCtor()
    recognition.lang = 'en-US'
    recognition.interimResults = true
    recognition.continuous = false
    recognition.onresult = (event: any) => {
      const transcript = Array.from(event.results)
        .map((result: any) => result[0]?.transcript ?? '')
        .join('')
      setInput(transcript)
      setStatus('Voice captured')
    }
    recognition.onend = () => {
      setListening(false)
    }
    recognition.onerror = () => {
      setError('Voice input is not available in this browser.')
      setListening(false)
    }
    speechRecognitionRef.current = recognition
  }, [])

  const canUseMic = Boolean(speechRecognitionRef.current)

  async function speak(text: string) {
    window.speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(text)
    utterance.rate = 1
    utterance.pitch = 1.05
    utterance.lang = 'en-US'
    window.speechSynthesis.speak(utterance)
  }

  async function sendText(text: string) {
    setError('')
    setIsSending(true)
    try {
      const result = await sendChatMessage({
        text,
        conversationId: conversationId ?? undefined,
      })
      setConversationId(result.conversation.id)
      setMessages(result.conversation.messages.map((message: { role: 'user' | 'jarvis'; content: string }) => ({
        role: message.role,
        content: message.content,
      })))
      setStatus('Jarvis replied')
      speak(result.assistant_message.content)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send message')
    } finally {
      setIsSending(false)
    }
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!input.trim()) return
    const value = input.trim()
    setInput('')
    await sendText(value)
  }

  async function startVoiceCapture() {
    setError('')
    if (speechRecognitionRef.current) {
      setListening(true)
      setStatus('Listening...')
      speechRecognitionRef.current.start()
      return
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const recorder = new MediaRecorder(stream)
    chunksRef.current = []
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunksRef.current.push(event.data)
    }
    recorder.onstop = async () => {
      const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' })
      stream.getTracks().forEach((track) => track.stop())
      setIsSending(true)
      try {
        const result = await sendChatMessage({
          audio: blob,
          conversationId: conversationId ?? undefined,
        })
        setConversationId(result.conversation.id)
        setMessages(result.conversation.messages.map((message: { role: 'user' | 'jarvis'; content: string }) => ({
          role: message.role,
          content: message.content,
        })))
        const reply = result.assistant_message.content
        setStatus(result.transcript ? `Heard: ${result.transcript}` : 'Voice processed')
        speak(reply)
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Voice processing failed')
      } finally {
        setIsSending(false)
        setListening(false)
      }
    }
    recorder.start()
    setListening(true)
    setStatus('Recording...')
    setTimeout(() => recorder.stop(), 5000)
  }

  return (
    <div className={styles.wrapper}>
      <div className={styles.bg} aria-hidden />
      <header className={styles.header}>
        <div>
          <h1 className={styles.brand}>Jarvis</h1>
          <p className={styles.tagline}>Voice-first intelligence for your day</p>
        </div>
        <button type="button" onClick={handleLogout} className={styles.logout}>
          Sign out
        </button>
      </header>
      <main className={styles.main}>
        <section className={styles.panel}>
          <div className={styles.panelHeader}>
            <div>
              <p className={styles.panelEyebrow}>Conversation</p>
              <h2 className={styles.panelTitle}>Speak or type to Jarvis</h2>
            </div>
            <span className={styles.status}>{status}</span>
          </div>

          <div className={styles.chatWindow}>
            {messages.length === 0 ? (
              <div className={styles.emptyState}>
                <p className={styles.emptyTitle}>Jarvis is ready.</p>
                <p className={styles.emptyText}>
                  Click the mic to speak, or type a message and send it.
                </p>
              </div>
            ) : (
              messages.map((message, index) => (
                <div
                  key={`${message.role}-${index}`}
                  className={`${styles.message} ${
                    message.role === 'user' ? styles.userMessage : styles.jarvisMessage
                  }`}
                >
                  <span className={styles.messageRole}>
                    {message.role === 'user' ? 'You' : 'Jarvis'}
                  </span>
                  <p>{message.content}</p>
                </div>
              ))
            )}
          </div>

          <form className={styles.inputBar} onSubmit={handleSubmit}>
            <button
              type="button"
              className={`${styles.micButton} ${listening ? styles.micActive : ''}`}
              onClick={startVoiceCapture}
              disabled={isSending || listening}
              title={canUseMic ? 'Speak now' : 'Use browser speech fallback'}
            >
              {listening ? 'Listening...' : 'Mic'}
            </button>
            <input
              type="text"
              className={styles.textInput}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Type a message to Jarvis..."
              disabled={isSending}
            />
            <button type="submit" className={styles.sendButton} disabled={isSending}>
              {isSending ? 'Sending...' : 'Send'}
            </button>
          </form>

          {error && <p className={styles.error}>{error}</p>}
        </section>
      </main>
    </div>
  )
}
