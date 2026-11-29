"""EchoMind — local media workspace. Run: streamlit run app.py."""
from __future__ import annotations

import html
import os
import sqlite3
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from modules.auth import AuthError, authenticate_user, register_user
from modules.database import Database, DatabaseError
from modules.audio_processor import (
    MediaError, download_youtube_audio, processing_workspace, save_upload, transcribe_audio,
)
from modules.rag_engine import RAGEngine, RAGError
from modules.visuals import aurora_background, sound_mark, waveform, reveal_text, assistant_orb
from modules.hosted_auth import configuration, local_owner, verify_identity
from modules.login_component import render_auth

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env', override=False)
DATA_DIR = Path(os.getenv('ECHOMIND_DATA_DIR', str(ROOT / 'data'))).expanduser()
DB_PATH = Path(os.getenv('ECHOMIND_DB_PATH', str(DATA_DIR / 'echomind.db'))).expanduser()
MODEL_NAME = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite').strip() or 'gemini-3.5-flash-lite'

st.set_page_config(page_title='EchoMind · Media workspace', page_icon='◉', layout='wide')


def escape(value: object) -> str:
    return html.escape(str(value))


def init_state() -> None:
    for key, value in {'user': None, 'active_id': None, 'dark_mode': False, 'notice': None, 'chat_focus': False, 'dashboard_seen': False}.items():
        st.session_state.setdefault(key, value)


def theme() -> None:
    dark = bool(st.session_state.user and st.session_state.dark_mode)
    palette = (
        '--bg:#10141e;--surface:#171e2b;--subtle:#202a3c;--ink:#f0f3fa;'
        '--muted:#a7b4ca;--line:#303d54;--accent:#8ab4ff;--on-accent:#111e38;--wash:#253654;'
        '--shadow:0 8px 32px rgba(0,0,0,.12);'
        if dark else
        '--bg:#f4f6fa;--surface:#ffffff;--subtle:#edf1f8;--ink:#17233b;'
        '--muted:#5c6b83;--line:#dce3ee;--accent:#315fe8;--on-accent:#ffffff;--wash:#eaf0ff;'
        '--shadow:0 8px 32px rgba(23,43,38,.035);'
    )
    css = (ROOT / 'assets' / 'echomind.css').read_text(encoding='utf-8')
    if not st.session_state.user:
        css += (
            "\nbody:has(.st-key-react_login_route) [data-testid=stMainBlockContainer]{max-width:none;padding:0;}"
            "\nbody:has(.st-key-react_login_route) [data-testid=stMain]{background:#0b101c;}"
        )
    st.html('<style>:root{' + palette + 'color-scheme:' + ('dark' if dark else 'light') + ';}' + css + '</style>')


def caption(text: str) -> None:
    st.html(f'<p class="caption">{escape(text)}</p>')


def brand() -> None:
    st.html('<div class="brand">' + sound_mark() + '<span>EchoMind<span class="brand-period">.</span></span></div>')


def api_key() -> str:
    key = os.getenv('GEMINI_API_KEY', '').strip()
    if key:
        return key
    try:
        return str(st.secrets.get('GEMINI_API_KEY', '')).strip()
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        return ''


def engine() -> RAGEngine:
    # Model weights and Chroma clients cache inside the service, never user results.
    return RAGEngine(DATA_DIR, api_key(), MODEL_NAME, os.getenv('GEMINI_FALLBACK_MODEL', ''), os.getenv('OLLAMA_FALLBACK_MODEL', ''), os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434'))


def switch_session(session_id: str | None) -> None:
    st.session_state.active_id = session_id
    for key in list(st.session_state):
        if key.startswith(('question_', 'confirm_delete_', 'upload_', 'mic_', 'url_', 'title_', 'consent_', 'chat_error_', 'chat_retry_')):
            del st.session_state[key]
    st.session_state.chat_focus = False
    st.session_state.pop('suggested_question', None)


def sign_in(user: dict) -> None:
    dark = st.session_state.dark_mode
    st.session_state.clear()
    init_state()
    st.session_state.dark_mode = dark
    st.session_state.user = user
    st.rerun()


def auth_screen(db: Database) -> None:
    config = configuration()
    try:
        with st.container(key='react_login_route'):
            request = render_auth(config, st.session_state.get('auth_response', {}))
    except FileNotFoundError:
        st.error('The EchoMind login bundle is missing. Build it from frontend/auth and restart EchoMind.')
        return
    if not isinstance(request, dict):
        return

    def field(name: str) -> str:
        value = request.get(name)
        return value if isinstance(value, str) else ''

    response = {'id': field('id')}
    action = field('action')
    username, password = field('username'), field('password')
    try:
        if action == 'local-signup':
            if password != field('confirmation'):
                raise AuthError('The passwords do not match.')
            sign_in(register_user(db, username, password))
        elif action == 'local-login':
            user = authenticate_user(db, username, password)
            if not user:
                raise AuthError('The username or password is incorrect.')
            sign_in(user)
        elif action in ('hosted-login', 'hosted-create', 'hosted-link'):
            identity = verify_identity(config, field('token'))
            link_user = None
            if action == 'hosted-link':
                link_user = authenticate_user(db, username, password)
                if not link_user:
                    raise AuthError('The username or password is incorrect.')
            user = local_owner(db, identity, create=action == 'hosted-create', link_user=link_user)
            if user:
                sign_in(user)
            response['chooseAccount'] = True
        else:
            return
    except AuthError as exc:
        response['error'] = str(exc)
    st.session_state.auth_response = response
    st.rerun()


def set_theme() -> None:
    st.session_state.dark_mode = bool(st.session_state.theme_toggle)


@st.dialog('Delete session?', on_dismiss=lambda: st.session_state.pop('pending_delete_id', None))
def delete_session_dialog(db: Database, user: dict, session_id: str) -> None:
    record = db.get_session(user['id'], session_id)
    if not record:
        st.session_state.pop('pending_delete_id', None)
        st.rerun()
    st.write(f'Delete “{record["title"]}”?')
    st.write('Its transcript, summary, chat history and search index will be permanently removed.')
    cancel, confirm = st.columns(2)
    if cancel.button('Cancel', use_container_width=True, key='cancel_delete'):
        st.session_state.pop('pending_delete_id', None)
        st.rerun()
    if confirm.button('Delete session', type='primary', use_container_width=True, key='confirm_delete'):
        try:
            engine().delete_index(user['id'], session_id)
            db.delete_session(user['id'], session_id)
        except (RAGError, DatabaseError, sqlite3.Error, OSError):
            st.error('The session could not be deleted. Please try again.')
            return
        if st.session_state.active_id == session_id:
            switch_session(None)
        st.session_state.notice = ('success', 'Session deleted.')
        st.session_state.pop('pending_delete_id', None)
        st.rerun()


def sidebar(db: Database, user: dict) -> None:
    with st.sidebar:
        brand()
        st.button('New session', icon=':material/edit_square:', type='secondary', key='new_session', use_container_width=True,
                  on_click=switch_session, args=(None,))
        search = st.text_input('Search sessions', placeholder='Search sessions', label_visibility='collapsed', icon=':material/search:')
        sessions = db.list_sessions(user['id'], limit=1000)
        filtered = [s for s in sessions if search.casefold() in s['title'].casefold()]
        with st.container(border=False, key='session_list'):
            if not sessions:
                caption('No saved sessions yet.')
            elif not filtered:
                caption('No sessions match your search.')
            last_group = None
            for item in filtered:
                # Metadata from a pre-pin reader can survive a live code update.
                # An absent optional flag must never block access to saved work.
                is_pinned = bool(item.get('is_pinned', False))
                group = 'Pinned' if is_pinned else 'Recent'
                if group != last_group:
                    st.html(f'<div class="sidebar-label">{group}</div>')
                    last_group = group
                with st.container(key='session_row_' + item['id']):
                    title_col, menu_col = st.columns([5, 1], gap='small', vertical_alignment='center')
                    with title_col:
                        st.button(item['title'], icon=':material/push_pin:' if is_pinned else ':material/description:',
                                  key='history_' + item['id'], type='primary' if item['id'] == st.session_state.active_id else 'secondary',
                                  use_container_width=True, help=item['title'], on_click=switch_session, args=(item['id'],))
                    with menu_col:
                        with st.popover('Session options', icon=':material/more_horiz:', key='session_menu_' + item['id'],
                                        help='Options for ' + item['title'], use_container_width=True):
                            if st.button('Unpin session' if is_pinned else 'Pin session', icon=':material/push_pin:',
                                         key='pin_' + item['id'], use_container_width=True):
                                db.set_session_pinned(user['id'], item['id'], not is_pinned)
                                st.rerun()
                            if st.button('Delete session', icon=':material/delete:', key='delete_' + item['id'], use_container_width=True):
                                st.session_state.pending_delete_id = item['id']
        with st.container(key='sidebar_footer'):
            with st.container(key='theme_switch'):
                st.toggle('Dark mode', value=st.session_state.dark_mode, key='theme_toggle',
                          on_change=set_theme)
            st.html(f'<div class="account"><span class="avatar">{escape(user["username"][:1].upper())}</span><strong>{escape(user["username"])}</strong></div>')
            if st.button('Sign out', icon=':material/logout:', use_container_width=True):
                dark = st.session_state.dark_mode
                st.session_state.clear()
                init_state()
                st.session_state.dark_mode = dark
                st.rerun()


def process_media(db: Database, user: dict, mode: str, payload: object, title: str, *, consent: bool = False) -> None:
    """Save the transcript before optional cloud work so failure never discards it."""
    if not payload:
        st.warning('Add a recording or a YouTube video URL first.')
        return
    if not consent:
        st.warning('Confirm that you own this media or have permission to process it.')
        return
    record = None
    try:
        with st.status('Preparing your recording…', expanded=True) as status:
            progress = st.progress(5, text='Preparing audio')
            with processing_workspace(DATA_DIR / 'tmp') as workspace:
                duration = 0.0
                if mode == 'YouTube URL':
                    path, detected_title, duration = download_youtube_audio(str(payload), workspace)
                else:
                    path = save_upload(payload, workspace, microphone=mode == 'Live Mic')
                    detected_title = 'Microphone recording' if mode == 'Live Mic' else Path(payload.name).stem
                progress.progress(20, text='Transcribing your recording')
                transcript = transcribe_audio(path, DATA_DIR / 'models')
                record = db.create_session(
                    user['id'], title.strip() or detected_title, mode,
                    transcript['text'], language=transcript.get('language', ''),
                    duration=transcript.get('duration', duration) or duration,
                )
            st.session_state.active_id = record['id']
            progress.progress(60, text='Preparing transcript search')
            rag = engine()
            rag.index_transcript(user['id'], record['id'], record['transcript'])
            progress.progress(80, text='Writing your executive summary')
            summary = rag.summarize(record['transcript'])
            db.update_summary(user['id'], record['id'], summary)
            progress.progress(100, text='Your session is ready')
            status.update(label='Your session is ready', state='complete', expanded=False)
        st.session_state.notice = ('success', 'Your session is ready.')
    except (MediaError, RAGError, DatabaseError, OSError, sqlite3.Error) as exc:
        message = str(exc) if isinstance(exc, (MediaError, RAGError, DatabaseError)) else 'The local file or database could not be accessed. Check available storage and permissions.'
        if record:
            st.session_state.notice = ('warning', 'Your transcript is saved. ' + message)
        else:
            st.error(message)
            return
    except Exception:
        # Never expose provider responses, credentials, local paths or stack traces.
        if record:
            st.session_state.notice = ('warning', 'Your transcript is saved. Processing stopped unexpectedly; retry the summary from your session.')
        else:
            st.error('The recording could not be processed. Check the file and installed dependencies, then try again.')
            return
    st.rerun()


def reset_consent(source: str) -> None:
    st.session_state['consent_' + source] = False


def media_consent(source: str) -> bool:
    return st.checkbox('I own this media or have permission to process it.', key='consent_' + source)


def dashboard(db: Database, user: dict) -> None:
    animate = not st.session_state.dashboard_seen
    st.session_state.dashboard_seen = True
    with st.container(key='dashboard'):
        st.html('<section class="dashboard-heading"><div><h1>' + reveal_text('What will you uncover?', animate=animate) + '</h1><p>Turn a recording into notes and answers.</p></div><div class="dashboard-signal" aria-hidden="true">' + waveform() + '</div></section>')
        with st.container(border=True, key='composer'):
            st.html('<div class="card-heading"><h2>New recording</h2><span>English audio · up to 500 MB</span></div>')
            upload, youtube, mic = st.tabs(['Upload Media', 'YouTube URL', 'Live Mic'])
            with upload:
                media = st.file_uploader('Choose audio or video', type=['mp3', 'mp4'], key='upload_media',
                                         help='MP3 or MP4. Maximum duration: 3 hours.', on_change=reset_consent, args=('upload',))
                title = st.text_input('Session title (optional)', placeholder='e.g. Research methods lecture', key='title_upload')
                consent = media_consent('upload')
                if st.button('Create summary', icon=':material/arrow_forward:', key='process_upload', type='primary', use_container_width=True, disabled=not (media and consent)):
                    process_media(db, user, 'Upload Media', media, title, consent=consent)
            with youtube:
                url = st.text_input('YouTube video URL', placeholder='https://www.youtube.com/watch?v=…', key='url_youtube',
                                    help='One public video, up to 3 hours. No playlists or live streams.', on_change=reset_consent, args=('youtube',))
                title = st.text_input('Session title (optional)', key='title_youtube')
                consent = media_consent('youtube')
                if st.button('Create summary', icon=':material/arrow_forward:', key='process_youtube', type='primary', use_container_width=True, disabled=not (url.strip() and consent)):
                    process_media(db, user, 'YouTube URL', url, title, consent=consent)
            with mic:
                recording = st.audio_input('Record your audio', key='mic_audio', on_change=reset_consent, args=('mic',))
                title = st.text_input('Session title (optional)', key='title_mic')
                consent = media_consent('mic')
                if st.button('Create summary', icon=':material/arrow_forward:', key='process_mic', type='primary', use_container_width=True, disabled=not (recording and consent)):
                    process_media(db, user, 'Live Mic', recording, title, consent=consent)
        if not api_key():
            st.info('Add GEMINI_API_KEY to .env for summaries and chat. Local transcription still works.')


def retry_summary(db: Database, user: dict, record: dict) -> None:
    try:
        with st.spinner('Writing your executive summary…'):
            rag = engine()
            rag.index_transcript(user['id'], record['id'], record['transcript'])
            db.update_summary(user['id'], record['id'], rag.summarize(record['transcript']))
        st.rerun()
    except RAGError as exc:
        st.error(str(exc))


def chat_message(role: str, content: str, sources: list | None = None) -> None:
    with st.container(key=None):
        with st.chat_message(role, avatar=':material/person:' if role == 'user' else ':material/graphic_eq:'):
            # Marker scopes message styling without changing Streamlit semantics.
            st.html(f'<span class="message-role message-{role}">{"You" if role == "user" else "EchoMind"}</span>')
            st.markdown(content)
            if sources:
                with st.expander(f'{len(sources)} transcript source' + ('s' if len(sources) != 1 else '')):
                    for number, source in enumerate(sources, 1):
                        st.html(f'<article class="source-card"><strong>[{number}] Transcript excerpt</strong><p>{escape(source["text"])}</p></article>')


def render_chat(db: Database, user: dict, record: dict) -> None:
    with st.container(border=True, key='chat_panel'):
        st.html('<div class="chat-heading">' + sound_mark() + '<div><h2>EchoMind</h2><span>Ask this recording</span></div></div>')
        messages = db.get_messages(user['id'], record['id'])
        error_key = 'chat_error_' + record['id']
        retry_question = None
        if messages:
            with st.container(key='chat_export'):
                export = '\n\n'.join('## ' + ('You' if m['role'] == 'user' else 'EchoMind') + '\n' + m['content'] +
                                      ''.join(f'\n\n[{i}] {s["text"]}' for i, s in enumerate(m.get('sources') or [], 1)) for m in messages)
                st.download_button('Save conversation', export, file_name='echomind-conversation.md', mime='text/markdown', icon=':material/download:')
        chat_scroll = st.container(height=500 if st.session_state.chat_focus else 440, border=False, key='chat_scroll', autoscroll=True)
        with chat_scroll:
            if not messages:
                st.html('<div class="chat-empty">' + assistant_orb() + '<h3>Explore this recording</h3></div>')
                for question in ['What are the main takeaways?', 'Explain the key concepts.', 'Which actions need a follow-up?']:
                    st.button(question, key=f'suggestion_{record["id"]}_{question}', icon=':material/arrow_outward:', use_container_width=True,
                              on_click=lambda q=question: st.session_state.update(suggested_question=q))
            for message in messages:
                chat_message(message['role'], message['content'], message.get('sources'))
            failure = st.session_state.get(error_key)
            if failure:
                chat_message('user', failure['question'])
                st.error(failure['message'])
                if st.button('Retry answer', key='chat_retry_' + record['id'], icon=':material/refresh:'):
                    retry_question = failure['question']
        question = st.chat_input('Ask about this recording…', key='question_' + record['id'], max_chars=2000)
        question = question or st.session_state.pop('suggested_question', None) or retry_question
        if question and question.strip():
            st.session_state.pop(error_key, None)
            try:
                # Recheck ownership before every read, index or query.
                current = db.get_session(user['id'], record['id'])
                if not current:
                    st.error('This session is no longer available.')
                    return
                with chat_scroll:
                    if not retry_question:
                        chat_message('user', question.strip())
                    with st.chat_message('assistant', avatar=':material/graphic_eq:'):
                        with st.spinner('Reading the relevant passages…'):
                            rag = engine()
                            rag.index_transcript(user['id'], current['id'], current['transcript'])
                            result = rag.answer(user['id'], current['id'], question.strip(), history=messages[-6:])
                            db.add_exchange(user['id'], current['id'], question.strip(), result['answer'], result['sources'])
                st.rerun()
            except RAGError as exc:
                st.session_state[error_key] = {'question': question.strip(), 'message': str(exc)}
                st.rerun()


def workspace(db: Database, user: dict, record: dict) -> None:
    words = len(record['transcript'].split())
    duration = record.get('duration', 0) or 0
    meta = f'{record["source"]}  ·  {record["created_at"][:10]}  ·  {words:,} words'
    if duration:
        meta += f'  ·  {int(duration // 60)}m {int(duration % 60):02d}s'
    with st.container(key='workspace_header'):
        heading, controls = st.columns([4, 1.2], vertical_alignment='center')
        with heading:
            st.html(f'<header class="session-heading"><h1>{escape(record["title"])}</h1><p class="session-meta">{escape(meta)}</p></header>')
        with controls:
            if st.button('Back to notes' if st.session_state.chat_focus else 'Expand chat',
                         icon=':material/arrow_back:' if st.session_state.chat_focus else ':material/open_in_full:', key='toggle_chat_focus', use_container_width=True):
                st.session_state.chat_focus = not st.session_state.chat_focus
                st.rerun()
    if st.session_state.chat_focus:
        with st.container(key='chat_focus'):
            render_chat(db, user, record)
        caption('AI can make mistakes. Verify important details against the transcript.')
        return
    reader, chat = st.columns([1.25, 1], gap='medium')
    with reader:
        with st.container(border=True, key='reader'):
            summary, transcript = st.tabs(['Executive Summary', 'Full Transcript'])
            with summary:
                if record['summary']:
                    st.markdown(record['summary'])
                    st.divider()
                    st.download_button('Download summary', record['summary'], file_name='echomind-summary.md', mime='text/markdown', icon=':material/download:')
                else:
                    st.info('Your transcript is ready. Create the summary when Gemini is available.')
                    if st.button('Retry summary', type='primary'):
                        retry_summary(db, user, record)
            with transcript:
                with st.container(height=480, border=False):
                    st.html('<div class="transcript-content">' + escape(record['transcript']) + '</div>')
                st.download_button('Download transcript', record['transcript'], file_name='echomind-transcript.txt', mime='text/plain', icon=':material/download:')
    with chat:
        render_chat(db, user, record)
    caption('AI can make mistakes. Verify important details against the transcript.')


def main() -> None:
    init_state()
    theme()
    try:
        db = Database(DB_PATH)
        user = st.session_state.user
        if not user:
            auth_screen(db)
            return
        sidebar(db, user)
        notice = st.session_state.pop('notice', None)
        if notice:
            getattr(st, notice[0])(notice[1])
        record = db.get_session(user['id'], st.session_state.active_id) if st.session_state.active_id else None
        if st.session_state.active_id and not record:
            switch_session(None)
            st.warning('That session is no longer available in your library.')
        if record:
            workspace(db, user, record)
        else:
            dashboard(db, user)
        if st.session_state.get('pending_delete_id'):
            delete_session_dialog(db, user, st.session_state.pending_delete_id)
    except (DatabaseError, sqlite3.Error, OSError):
        st.error('EchoMind could not access local storage. Check the data directory permissions and free disk space, then reload.')


if __name__ == '__main__':
    main()
