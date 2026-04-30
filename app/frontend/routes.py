from flask import render_template, redirect, url_for, request, flash, jsonify, Response, send_file
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies, create_access_token, set_access_cookies
from app.extensions import db
from app.models.user import User
from app.models.track import Track
from app.models.playlist import Playlist
from app.models.favorite import Favorite
from app.models.listening_event import ListeningEvent
from app.models.comment import Comment
from app.models.follow import Follow
from sqlalchemy import func, desc
import datetime
import os
import hashlib
import uuid
from werkzeug.utils import secure_filename
from PIL import Image
import io

from . import frontend

def get_current_user():
    try:
        user_id = get_jwt_identity()
        if user_id:
            return User.query.get(int(user_id))
    except:
        pass
    return None

UPLOAD_FOLDER = 'app/static/uploads'
ALLOWED_EXTENSIONS = {'mp3', 'wav', 'flac', 'ogg', 'm4a'}
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}


def allowed_image_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def optimize_image(image_file, max_size=(500, 500), quality=85):
    """
    Converts any image to WebP, resizes it, and returns the bytes.
    If conversion fails, returns None.
    """
    try:
        img = Image.open(image_file)
        if img.mode in ('RGBA', 'LA', 'P'):
            img = img.convert('RGB')
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, format='WEBP', quality=quality, optimize=True)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        print(f"Image optimization failed: {e}")
        return None

@frontend.route('/')
def index():
    user = get_current_user()
    trending = Track.query.order_by(Track.play_count.desc()).limit(10).all()
    recent = Track.query.order_by(Track.created_at.desc()).limit(10).all()

    # Jump Back In – recently played by the user
    recent_played = []
    if user:
        recent_played = db.session.query(Track).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
            .filter(ListeningEvent.user_id == user.id)\
            .order_by(desc(ListeningEvent.created_at))\
            .limit(10).all()

    made_for_you = []
    if user:
        top_genres = db.session.query(
            Track.genre, func.count(ListeningEvent.id).label('cnt')
        ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
         .filter(ListeningEvent.user_id == user.id, Track.genre.isnot(None))\
         .group_by(Track.genre)\
         .order_by(desc('cnt'))\
         .limit(3).all()
        if top_genres:
            genre_list = [g[0] for g in top_genres]
            listened_ids = db.session.query(ListeningEvent.track_id).filter_by(user_id=user.id).subquery()
            made_for_you = Track.query.filter(
                Track.genre.in_(genre_list),
                Track.id.notin_(listened_ids)
            ).order_by(Track.play_count.desc()).limit(10).all()
        if not made_for_you:
            made_for_you = trending[:10]
    else:
        made_for_you = trending[:10]

    # Popular public playlists
    popular_playlists = Playlist.query.filter_by(is_public=True).order_by(Playlist.created_at.desc()).limit(10).all()

    return render_template('index.html',
                         trending=trending,
                         recent=recent,
                         recent_played=recent_played,
                         made_for_you=made_for_you,
                         popular_playlists=popular_playlists)


@frontend.route('/library')
@jwt_required()
def library():
    user = get_current_user()
    favorites = Favorite.query.filter_by(user_id=user.id).join(Track).order_by(Favorite.created_at.desc()).limit(50).all()
    favorite_tracks = [fav.track for fav in favorites]
    playlists = Playlist.query.filter_by(user_id=user.id).all()
    user_tracks = Track.query.filter_by(uploaded_by=user.id).order_by(Track.created_at.desc()).all()
    return render_template('library.html', favorites=favorite_tracks, playlists=playlists, user_tracks=user_tracks)

@frontend.route('/playlists')
@jwt_required()
def playlists():
    user = get_current_user()
    playlists = Playlist.query.filter_by(user_id=user.id).order_by(Playlist.created_at.desc()).all()
    return render_template('playlists.html', playlists=playlists)

@frontend.route('/playlist/<int:playlist_id>')
def playlist_detail(playlist_id):
    playlist = Playlist.query.get_or_404(playlist_id)
    user = get_current_user()
    if not playlist.is_public and (not user or playlist.user_id != user.id):
        flash('This playlist is private.', 'danger')
        return redirect(url_for('frontend.index'))
    return render_template('playlist_detail.html', playlist=playlist)

@frontend.route('/create-playlist', methods=['GET', 'POST'])
@jwt_required()
def create_playlist():
    user = get_current_user()
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        is_public = 'is_public' in request.form
        if not name:
            flash('Playlist name required', 'danger')
        else:
            playlist = Playlist(name=name, description=description, is_public=is_public, user_id=user.id)
            db.session.add(playlist)
            db.session.commit()
            flash('Playlist created', 'success')
            return redirect(url_for('frontend.playlist_detail', playlist_id=playlist.id))
    return render_template('create_playlist.html')

@frontend.route('/edit-playlist/<int:playlist_id>', methods=['GET', 'POST'])
@jwt_required()
def edit_playlist(playlist_id):
    playlist = Playlist.query.get_or_404(playlist_id)
    user = get_current_user()
    if playlist.user_id != user.id:
        flash('You are not the owner of this playlist.', 'danger')
        return redirect(url_for('frontend.playlist_detail', playlist_id=playlist.id))
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        is_public = 'is_public' in request.form
        if not name:
            flash('Playlist name required', 'danger')
        else:
            playlist.name = name
            playlist.description = description
            playlist.is_public = is_public
            db.session.commit()
            flash('Playlist updated', 'success')
            return redirect(url_for('frontend.playlist_detail', playlist_id=playlist.id))
    return render_template('edit_playlist.html', playlist=playlist)

@frontend.route('/search')
def search():
    q = request.args.get('q', '')
    tracks = []
    if q:
        tracks = Track.query.filter(
            Track.title.ilike(f'%{q}%') |
            Track.artist.ilike(f'%{q}%') |
            Track.album.ilike(f'%{q}%')
        ).limit(50).all()
    return render_template('search.html', q=q, tracks=tracks)

@frontend.route('/track/<int:track_id>')
def track_detail(track_id):
    track = Track.query.get_or_404(track_id)
    related = Track.query.filter(Track.genre == track.genre, Track.id != track.id).limit(5).all()
    return render_template('track_detail.html', track=track, related=related)

@frontend.route('/profile')
@jwt_required()
def profile():
    profile_user = get_current_user()
    # Listening stats
    total_seconds = db.session.query(db.func.sum(ListeningEvent.listened_seconds)).filter_by(user_id=profile_user.id).scalar() or 0
    favorites_count = Favorite.query.filter_by(user_id=profile_user.id).count()
    playlists_count = Playlist.query.filter_by(user_id=profile_user.id).count()
    comments_count = Comment.query.filter_by(user_id=profile_user.id).count()
    following_count = Follow.query.filter_by(follower_id=profile_user.id).count()
    followers_count = Follow.query.filter_by(followed_id=profile_user.id).count()

    # Top Artists
    top_artists = db.session.query(
        Track.artist,
        func.count(ListeningEvent.id).label('play_count')
    ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
     .filter(ListeningEvent.user_id == profile_user.id, Track.artist.isnot(None))\
     .group_by(Track.artist)\
     .order_by(func.count(ListeningEvent.id).desc())\
     .limit(6).all()
    top_artists = [{'name': a[0], 'plays': a[1]} for a in top_artists]

    # Top Genres
    top_genres = db.session.query(
        Track.genre,
        func.count(ListeningEvent.id).label('play_count')
    ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
     .filter(ListeningEvent.user_id == profile_user.id, Track.genre.isnot(None))\
     .group_by(Track.genre)\
     .order_by(func.count(ListeningEvent.id).desc())\
     .limit(6).all()
    top_genres = [{'genre': g[0], 'plays': g[1]} for g in top_genres]

    user_tracks = Track.query.filter_by(uploaded_by=profile_user.id).order_by(Track.created_at.desc()).limit(10).all()

    listening_stats = {
        'total_seconds': total_seconds,
        'favorites': favorites_count,
        'playlists': playlists_count,
        'comments': comments_count,
        'following': following_count,
        'followers': followers_count,
        'top_artists': top_artists,
        'top_genres': top_genres
    }
    return render_template('profile.html', profile_user=profile_user, stats=listening_stats, user_tracks=user_tracks)

@frontend.route('/favorites')
@jwt_required()
def favorites():
    user = get_current_user()
    favorites = Favorite.query.filter_by(user_id=user.id).join(Track).order_by(Favorite.created_at.desc()).all()
    tracks = [fav.track for fav in favorites]
    return render_template('favorites.html', tracks=tracks)

@frontend.route('/history')
@jwt_required()
def history():
    user = get_current_user()
    events = ListeningEvent.query.filter_by(user_id=user.id).order_by(ListeningEvent.created_at.desc()).limit(50).all()
    tracks = [event.track for event in events]
    return render_template('history.html', tracks=tracks)

@frontend.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            access_token = create_access_token(identity=str(user.id))
            response = redirect(url_for('frontend.index'))
            set_access_cookies(response, access_token)
            return response
        else:
            flash('Invalid credentials', 'danger')
    return render_template('login.html')

@frontend.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form.get('email')
        username = request.form.get('username')
        password = request.form.get('password')
        if not email or not username or not password:
            flash('All fields required', 'danger')
        elif User.query.filter_by(email=email).first():
            flash('Email already registered', 'danger')
        elif User.query.filter_by(username=username).first():
            flash('Username taken', 'danger')
        else:
            user = User(email=email, username=username)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            access_token = create_access_token(identity=str(user.id))
            response = redirect(url_for('frontend.index'))
            set_access_cookies(response, access_token)
            return response
    return render_template('register.html')

@frontend.route('/settings')
@jwt_required()
def settings():
    return render_template('settings.html')

@frontend.route('/api/user/change-password', methods=['POST'])
@jwt_required()
def change_password():
    user = get_current_user()
    data = request.get_json()
    current = data.get('current_password')
    new = data.get('new_password')
    if not user.check_password(current):
        return jsonify({'error': 'Current password is incorrect'}), 401
    if len(new) < 8:
        return jsonify({'error': 'Password must be at least 8 characters'}), 400
    user.set_password(new)
    db.session.commit()
    return jsonify({'message': 'Password updated'}), 200

@frontend.route('/api/user/delete-uploads', methods=['DELETE'])
@jwt_required()
def delete_uploads():
    user = get_current_user()
    tracks = Track.query.filter_by(uploaded_by=user.id).all()
    for track in tracks:
        file_path = os.path.join('app/static/uploads', track.file_key)
        if os.path.exists(file_path):
            os.remove(file_path)
        Favorite.query.filter_by(track_id=track.id).delete()
        Comment.query.filter_by(track_id=track.id).delete()
        ListeningEvent.query.filter_by(track_id=track.id).delete()
        db.session.delete(track)
    db.session.commit()
    return jsonify({'message': 'All uploaded tracks deleted'}), 200

@frontend.route('/api/user/delete-account', methods=['DELETE'])
@jwt_required()
def delete_account():
    user = get_current_user()
    from app.models.track import Track
    import os
    tracks = Track.query.filter_by(uploaded_by=user.id).all()
    for track in tracks:
        file_path = os.path.join('app/static/uploads', track.file_key)
        if os.path.exists(file_path):
            os.remove(file_path)
    db.session.delete(user)
    db.session.commit()
    return jsonify({'message': 'Account deleted'}), 200

@frontend.route('/logout')
def logout():
    response = redirect(url_for('frontend.index'))
    unset_jwt_cookies(response)
    return response


@frontend.route('/api/user/delete-track/<int:track_id>', methods=['DELETE'])
@jwt_required()
def delete_single_track(track_id):
    user = get_current_user()
    track = Track.query.get_or_404(track_id)
    if track.uploaded_by != user.id:
        return jsonify({'error': 'Unauthorized'}), 403

    file_path = os.path.join('app/static/uploads', track.file_key)
    if os.path.exists(file_path):
        os.remove(file_path)

    Favorite.query.filter_by(track_id=track.id).delete()
    Comment.query.filter_by(track_id=track.id).delete()
    ListeningEvent.query.filter_by(track_id=track.id).delete()

    db.session.delete(track)
    db.session.commit()

    return jsonify({'message': 'Track deleted successfully'}), 200


@frontend.route('/upload', methods=['GET', 'POST'])
@jwt_required()
def upload_track():
    user = get_current_user()
    if request.method == 'POST':
        if 'audio_file' not in request.files:
            flash('No file part', 'danger')
            return redirect(request.url)
        file = request.files['audio_file']
        if file.filename == '':
            flash('No selected file', 'danger')
            return redirect(request.url)
        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            unique_filename = f"{uuid.uuid4().hex}_{filename}"
            file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
            file.save(file_path)

            title = request.form.get('title', '').strip()
            artist = request.form.get('artist', '').strip()
            album = request.form.get('album', '').strip()
            genre = request.form.get('genre', '').strip()
            duration = 0

            cover_url = None
            if 'cover_image' in request.files:
                cover_file = request.files['cover_image']
                if cover_file and allowed_image_file(cover_file.filename):
                    # Optimize and convert to WebP
                    optimized_data = optimize_image(cover_file, max_size=(500, 500), quality=82)
                    if optimized_data:
                        cover_unique = f"{uuid.uuid4().hex}.webp"
                        cover_path = os.path.join(UPLOAD_FOLDER, cover_unique)
                        with open(cover_path, 'wb') as f:
                            f.write(optimized_data)
                        cover_url = url_for('static', filename=f'uploads/{cover_unique}')
                    else:
                        # Fallback to original image (no conversion)
                        cover_filename = secure_filename(cover_file.filename)
                        cover_unique = f"{uuid.uuid4().hex}_{cover_filename}"
                        cover_path = os.path.join(UPLOAD_FOLDER, cover_unique)
                        cover_file.save(cover_path)
                        cover_url = url_for('static', filename=f'uploads/{cover_unique}')
                        flash('Cover image could not be optimized – saved as original.', 'warning')

            track = Track(
                title=title or os.path.splitext(filename)[0],
                artist=artist,
                album=album,
                genre=genre,
                duration=duration,
                cover_url=cover_url,
                file_key=unique_filename,
                is_premium=False,
                uploaded_by=user.id
            )
            db.session.add(track)
            db.session.commit()
            flash('Track uploaded successfully!', 'success')
            return redirect(url_for('frontend.track_detail', track_id=track.id))
        else:
            flash('Invalid file type. Allowed: mp3, wav, flac, ogg, m4a', 'danger')
            return redirect(request.url)
    return render_template('upload_track.html')

@frontend.route('/community')
def community():
    tracks = Track.query.filter(Track.uploaded_by.isnot(None)).order_by(desc(Track.created_at)).all()
    return render_template('community.html', tracks=tracks)

@frontend.route('/trending')
def trending():
    tracks = Track.query.order_by(Track.play_count.desc()).limit(50).all()
    return render_template('trending.html', tracks=tracks)

@frontend.route('/artists')
def artists():
    artists_data = db.session.query(
        Track.artist,
        func.count(Track.id).label('track_count'),
        func.sum(Track.play_count).label('total_plays'),
        func.max(Track.cover_url).label('cover_url')
    ).filter(Track.artist.isnot(None)).group_by(Track.artist).order_by(func.sum(Track.play_count).desc()).limit(50).all()
    artists = [{'name': a[0], 'track_count': a[1], 'total_plays': a[2], 'cover_url': a[3] or url_for('static', filename='img/default-artist.png')} for a in artists_data]
    return render_template('artists.html', artists=artists)

@frontend.route('/artist/<artist_name>')
def artist_detail(artist_name):
    tracks = Track.query.filter_by(artist=artist_name).order_by(Track.play_count.desc()).all()
    return render_template('artist_detail.html', artist=artist_name, tracks=tracks)

@frontend.route('/genres')
def genres():
    genres_data = db.session.query(
        Track.genre,
        func.count(Track.id).label('track_count')
    ).filter(Track.genre.isnot(None)).group_by(Track.genre).order_by(func.count(Track.id).desc()).all()
    genres = [{'name': g[0], 'track_count': g[1]} for g in genres_data]
    return render_template('genres.html', genres=genres)

@frontend.route('/genre/<genre_name>')
def genre_detail(genre_name):
    tracks = Track.query.filter_by(genre=genre_name).order_by(Track.play_count.desc()).all()
    return render_template('genre_detail.html', genre=genre_name, tracks=tracks)




@frontend.route('/feed')
@jwt_required()
def feed():
    user = get_current_user()

    following_ids = db.session.query(Follow.followed_id).filter_by(follower_id=user.id).subquery()

    # Tracks recently uploaded by people you follow
    feed_uploads = Track.query\
        .filter(Track.uploaded_by.in_(following_ids))\
        .order_by(Track.created_at.desc())\
        .limit(30).all()

    # Tracks recently liked by people you follow
    feed_likes = db.session.query(Track)\
        .join(Favorite, Favorite.track_id == Track.id)\
        .filter(Favorite.user_id.in_(following_ids))\
        .order_by(Favorite.created_at.desc())\
        .limit(20).all()

    # Users who recently followed YOU
    recent_followers = db.session.query(User)\
        .join(Follow, Follow.follower_id == User.id)\
        .filter(Follow.followed_id == user.id)\
        .order_by(Follow.created_at.desc())\
        .limit(10).all()

    return render_template('feed.html',
                           feed_uploads=feed_uploads,
                           feed_likes=feed_likes,
                           recent_followers=recent_followers)



@frontend.route('/charts')
def charts():
    week_ago  = datetime.datetime.utcnow() - datetime.timedelta(days=7)
    month_ago = datetime.datetime.utcnow() - datetime.timedelta(days=30)

    def top_tracks_since(since, limit=20):
        return db.session.query(
            Track,
            func.count(ListeningEvent.id).label('period_plays')
        ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
         .filter(ListeningEvent.created_at >= since)\
         .group_by(Track.id)\
         .order_by(desc('period_plays'))\
         .limit(limit).all()

    weekly_top  = top_tracks_since(week_ago,  20)
    monthly_top = top_tracks_since(month_ago, 20)

    # Rising: new tracks (< 30 days old) with the most plays this week
    rising = db.session.query(
        Track,
        func.count(ListeningEvent.id).label('recent_plays')
    ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
     .filter(
         ListeningEvent.created_at >= week_ago,
         Track.created_at >= month_ago
     )\
     .group_by(Track.id)\
     .order_by(desc('recent_plays'))\
     .limit(10).all()

    return render_template('charts.html',
                           weekly_top=weekly_top,
                           monthly_top=monthly_top,
                           rising=rising)



@frontend.route('/discover')
def discover():
    genre = request.args.get('genre', '')
    sort  = request.args.get('sort', 'popular')   # popular | newest | random

    query = Track.query
    if genre:
        query = query.filter(Track.genre.ilike(f'%{genre}%'))

    if sort == 'newest':
        query = query.order_by(Track.created_at.desc())
    elif sort == 'random':
        query = query.order_by(func.random())
    else:
        query = query.order_by(Track.play_count.desc())

    tracks = query.limit(40).all()

    all_genres = [g[0] for g in
                  db.session.query(Track.genre).filter(Track.genre.isnot(None)).distinct().all()
                  if g[0]]

    return render_template('discover.html',
                           tracks=tracks,
                           all_genres=all_genres,
                           selected_genre=genre,
                           sort=sort)



@frontend.route('/radio/<int:track_id>')
def radio(track_id):
    seed_track = Track.query.get_or_404(track_id)

    radio_tracks = Track.query.filter(
        Track.genre == seed_track.genre,
        Track.id != seed_track.id
    ).order_by(func.random()).limit(30).all()

    # Pad with popular tracks if the genre is small
    if len(radio_tracks) < 10:
        existing_ids = [t.id for t in radio_tracks] + [seed_track.id]
        filler = Track.query.filter(Track.id.notin_(existing_ids))\
            .order_by(Track.play_count.desc()).limit(20).all()
        radio_tracks = radio_tracks + filler

    return render_template('radio.html',
                           seed_track=seed_track,
                           radio_tracks=radio_tracks)



@frontend.route('/stats')
@jwt_required()
def stats():
    user = get_current_user()
    thirty_days_ago = datetime.datetime.utcnow() - datetime.timedelta(days=30)

    # Daily plays + hours (last 30 days)
    daily_rows = db.session.query(
        func.date(ListeningEvent.created_at).label('day'),
        func.count(ListeningEvent.id).label('plays'),
        func.sum(ListeningEvent.listened_seconds).label('seconds')
    ).filter(
        ListeningEvent.user_id == user.id,
        ListeningEvent.created_at >= thirty_days_ago
    ).group_by(func.date(ListeningEvent.created_at))\
     .order_by('day').all()

    daily_labels = [str(r.day)   for r in daily_rows]
    daily_plays  = [r.plays      for r in daily_rows]
    daily_hours  = [round((r.seconds or 0) / 3600, 2) for r in daily_rows]

    # Personal top 10 tracks
    top_tracks = db.session.query(
        Track,
        func.count(ListeningEvent.id).label('play_count')
    ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
     .filter(ListeningEvent.user_id == user.id)\
     .group_by(Track.id)\
     .order_by(desc('play_count'))\
     .limit(10).all()

    # Aggregate numbers
    total_plays   = ListeningEvent.query.filter_by(user_id=user.id).count()
    total_seconds = db.session.query(func.sum(ListeningEvent.listened_seconds))\
                       .filter_by(user_id=user.id).scalar() or 0
    unique_artists = db.session.query(func.count(Track.artist.distinct()))\
                        .join(ListeningEvent, ListeningEvent.track_id == Track.id)\
                        .filter(ListeningEvent.user_id == user.id).scalar() or 0

    # Genre breakdown
    genre_dist = db.session.query(
        Track.genre,
        func.count(ListeningEvent.id).label('cnt')
    ).join(ListeningEvent, ListeningEvent.track_id == Track.id)\
     .filter(ListeningEvent.user_id == user.id, Track.genre.isnot(None))\
     .group_by(Track.genre)\
     .order_by(desc('cnt'))\
     .limit(8).all()

    return render_template('stats.html',
                           daily_labels=daily_labels,
                           daily_plays=daily_plays,
                           daily_hours=daily_hours,
                           top_tracks=top_tracks,
                           total_plays=total_plays,
                           total_seconds=total_seconds,
                           unique_artists=unique_artists,
                           genre_dist=genre_dist)



@frontend.route('/leaderboard')
def leaderboard():
    top_uploaders = db.session.query(
        User,
        func.count(Track.id).label('track_count'),
        func.sum(Track.play_count).label('total_plays')
    ).join(Track, Track.uploaded_by == User.id)\
     .group_by(User.id)\
     .order_by(desc('total_plays'))\
     .limit(20).all()

    top_listeners = db.session.query(
        User,
        func.count(ListeningEvent.id).label('play_count'),
        func.sum(ListeningEvent.listened_seconds).label('total_seconds')
    ).join(ListeningEvent, ListeningEvent.user_id == User.id)\
     .group_by(User.id)\
     .order_by(desc('play_count'))\
     .limit(20).all()

    most_followed = db.session.query(
        User,
        func.count(Follow.id).label('follower_count')
    ).join(Follow, Follow.followed_id == User.id)\
     .group_by(User.id)\
     .order_by(desc('follower_count'))\
     .limit(20).all()

    return render_template('leaderboard.html',
                           top_uploaders=top_uploaders,
                           top_listeners=top_listeners,
                           most_followed=most_followed)



@frontend.route('/user/<username>')
def user_profile(username):
    profile_user  = User.query.filter_by(username=username).first_or_404()
    current_user  = get_current_user()

    user_tracks = Track.query.filter_by(uploaded_by=profile_user.id)\
        .order_by(Track.play_count.desc()).limit(20).all()

    public_playlists = Playlist.query.filter_by(
        user_id=profile_user.id, is_public=True
    ).order_by(Playlist.created_at.desc()).limit(10).all()

    followers_count = Follow.query.filter_by(followed_id=profile_user.id).count()
    following_count = Follow.query.filter_by(follower_id=profile_user.id).count()
    total_plays     = db.session.query(func.sum(Track.play_count))\
                         .filter(Track.uploaded_by == profile_user.id).scalar() or 0

    is_following = False
    if current_user and current_user.id != profile_user.id:
        is_following = Follow.query.filter_by(
            follower_id=current_user.id,
            followed_id=profile_user.id
        ).first() is not None

    return render_template('user_profile.html',
                           profile_user=profile_user,
                           user_tracks=user_tracks,
                           public_playlists=public_playlists,
                           followers_count=followers_count,
                           following_count=following_count,
                           is_following=is_following,
                           total_plays=total_plays)



@frontend.route('/search/advanced')
def advanced_search():
    q         = request.args.get('q', '')
    genre     = request.args.get('genre', '')
    artist    = request.args.get('artist', '')
    sort      = request.args.get('sort', 'relevance')
    min_plays = request.args.get('min_plays', 0, type=int)

    query = Track.query
    if q:
        query = query.filter(
            Track.title.ilike(f'%{q}%') |
            Track.artist.ilike(f'%{q}%') |
            Track.album.ilike(f'%{q}%')
        )
    if genre:
        query = query.filter(Track.genre.ilike(f'%{genre}%'))
    if artist:
        query = query.filter(Track.artist.ilike(f'%{artist}%'))
    if min_plays:
        query = query.filter(Track.play_count >= min_plays)

    if sort == 'newest':
        query = query.order_by(Track.created_at.desc())
    elif sort == 'popular':
        query = query.order_by(Track.play_count.desc())
    elif sort == 'alpha':
        query = query.order_by(Track.title.asc())

    tracks     = query.limit(100).all()
    all_genres = [g[0] for g in
                  db.session.query(Track.genre).filter(Track.genre.isnot(None)).distinct().all()
                  if g[0]]

    return render_template('advanced_search.html',
                           tracks=tracks, q=q, genre=genre,
                           artist=artist, sort=sort, all_genres=all_genres)



@frontend.route('/api/track/<int:track_id>/listen', methods=['POST'])
@jwt_required(optional=True)
def record_listen(track_id):
    user  = get_current_user()
    track = Track.query.get_or_404(track_id)
    data  = request.get_json() or {}
    listened_seconds = int(data.get('listened_seconds', 0))

    track.play_count = (track.play_count or 0) + 1

    if user:
        event = ListeningEvent(
            user_id=user.id,
            track_id=track_id,
            listened_seconds=listened_seconds
        )
        db.session.add(event)

    db.session.commit()
    return jsonify({'play_count': track.play_count})


# ── API: Toggle favorite 

@frontend.route('/api/track/<int:track_id>/favorite', methods=['POST'])
@jwt_required()
def toggle_favorite(track_id):
    user  = get_current_user()
    Track.query.get_or_404(track_id)   # 404 guard

    existing = Favorite.query.filter_by(user_id=user.id, track_id=track_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({'favorited': False})

    fav = Favorite(user_id=user.id, track_id=track_id)
    db.session.add(fav)
    db.session.commit()
    return jsonify({'favorited': True})


# ── API: Follow / Unfollow a user 

@frontend.route('/api/user/<int:user_id>/follow', methods=['POST'])
@jwt_required()
def follow_user(user_id):
    current_user = get_current_user()
    if current_user.id == user_id:
        return jsonify({'error': 'Cannot follow yourself'}), 400

    target = User.query.get_or_404(user_id)
    existing = Follow.query.filter_by(
        follower_id=current_user.id,
        followed_id=user_id
    ).first()

    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({'following': False, 'message': f'Unfollowed {target.username}'})

    follow = Follow(follower_id=current_user.id, followed_id=user_id)
    db.session.add(follow)
    db.session.commit()
    return jsonify({'following': True, 'message': f'Now following {target.username}'})


# ── API: Search autocomplete / suggestions ────

@frontend.route('/api/search/suggest')
def search_suggest():
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])

    tracks = Track.query.filter(
        Track.title.ilike(f'%{q}%') | Track.artist.ilike(f'%{q}%')
    ).limit(12).all()

    suggestions, seen = [], set()
    for t in tracks:
        if t.title not in seen:
            suggestions.append({'type': 'track',  'label': t.title,  'sub': t.artist or '', 'id': t.id})
            seen.add(t.title)
        if t.artist and t.artist not in seen:
            suggestions.append({'type': 'artist', 'label': t.artist, 'sub': 'Artist',       'id': None})
            seen.add(t.artist)

    return jsonify(suggestions[:10])


# ── API: User search 
@frontend.route('/api/search/users')
def search_users():
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])
    users = User.query.filter(User.username.ilike(f'%{q}%')).limit(10).all()
    return jsonify([{'id': u.id, 'username': u.username} for u in users])


# ── API: Get + post comments on a track ───────

@frontend.route('/api/track/<int:track_id>/comments', methods=['GET'])
def get_track_comments(track_id):
    Track.query.get_or_404(track_id)
    comments = Comment.query.filter_by(track_id=track_id)\
        .order_by(Comment.created_at.desc()).limit(50).all()

    result = []
    for c in comments:
        # Support both 'text' and 'content' field names gracefully
        body = getattr(c, 'text', None) or getattr(c, 'content', '')
        result.append({
            'id':         c.id,
            'text':       body,
            'user':       c.user.username if c.user else 'Anonymous',
            'created_at': c.created_at.isoformat() if c.created_at else None,
        })
    return jsonify(result)


@frontend.route('/api/track/<int:track_id>/comments', methods=['POST'])
@jwt_required()
def post_comment(track_id):
    user = get_current_user()
    Track.query.get_or_404(track_id)
    data = request.get_json() or {}
    text = data.get('text', '').strip()

    if not text:
        return jsonify({'error': 'Comment cannot be empty'}), 400
    if len(text) > 500:
        return jsonify({'error': 'Comment too long (max 500 chars)'}), 400

    comment = Comment(track_id=track_id, user_id=user.id)
    if hasattr(comment, 'text'):
        comment.text = text
    elif hasattr(comment, 'content'):
        comment.content = text

    db.session.add(comment)
    db.session.commit()
    return jsonify({'message': 'Comment posted', 'id': comment.id}), 201


# ── API: Duplicate a playlist ─────────────────

@frontend.route('/api/playlist/<int:playlist_id>/duplicate', methods=['POST'])
@jwt_required()
def duplicate_playlist(playlist_id):
    user     = get_current_user()
    original = Playlist.query.get_or_404(playlist_id)

    if not original.is_public and original.user_id != user.id:
        return jsonify({'error': 'Access denied'}), 403

    new_playlist = Playlist(
        name=f"Copy of {original.name}",
        description=original.description,
        is_public=False,
        user_id=user.id
    )
    db.session.add(new_playlist)
    db.session.flush()   # get new_playlist.id before commit

    try:
        from app.models.playlist import PlaylistTrack
        for pt in original.tracks:
            db.session.add(PlaylistTrack(playlist_id=new_playlist.id, track_id=pt.track_id))
    except Exception:
        pass   # Silently skip if model doesn't exist or has no tracks attr

    db.session.commit()
    return jsonify({'message': 'Playlist duplicated', 'playlist_id': new_playlist.id})


# ── API: Playlist tracks as JSON (for JS player / queue) ──

@frontend.route('/api/playlist/<int:playlist_id>/tracks')
def playlist_tracks_json(playlist_id):
    playlist = Playlist.query.get_or_404(playlist_id)
    user = get_current_user()
    if not playlist.is_public and (not user or playlist.user_id != user.id):
        return jsonify({'error': 'Private playlist'}), 403

    tracks = []
    for pt in playlist.tracks:
        t = pt.track
        tracks.append({
            'id':       t.id,
            'title':    t.title,
            'artist':   t.artist,
            'cover_url':t.cover_url,
            'file_url': url_for('static', filename=f'uploads/{t.file_key}'),
            'duration': t.duration,
        })
    return jsonify(tracks)


# ── API: Recently played tracks for a user ────

@frontend.route('/api/user/<int:user_id>/recent')
def user_recent_tracks(user_id):
    User.query.get_or_404(user_id)
    events = ListeningEvent.query.filter_by(user_id=user_id)\
        .order_by(ListeningEvent.created_at.desc()).limit(10).all()

    tracks, seen = [], set()
    for e in events:
        if e.track_id not in seen:
            t = e.track
            tracks.append({'id': t.id, 'title': t.title, 'artist': t.artist, 'cover_url': t.cover_url})
            seen.add(e.track_id)
    return jsonify(tracks)



@frontend.route('/api/track-of-the-day')
def track_of_the_day():
    count = Track.query.count()
    if not count:
        return jsonify(None)
    today = datetime.date.today().isoformat()
    idx   = int(hashlib.md5(today.encode()).hexdigest(), 16) % count
    track = Track.query.offset(idx).first()
    if not track:
        return jsonify(None)
    return jsonify({
        'id':        track.id,
        'title':     track.title,
        'artist':    track.artist,
        'cover_url': track.cover_url,
        'genre':     track.genre,
        'file_url':  url_for('static', filename=f'uploads/{track.file_key}'),
    })




@frontend.route('/track/<int:track_id>/download')
@jwt_required()
def download_track(track_id):
    track     = Track.query.get_or_404(track_id)
    file_path = os.path.join(UPLOAD_FOLDER, track.file_key)

    if not os.path.exists(file_path):
        flash('File not found on server.', 'danger')
        return redirect(url_for('frontend.track_detail', track_id=track_id))

    ext           = track.file_key.rsplit('.', 1)[-1]
    artist_slug   = (track.artist or 'Unknown').replace('/', '-')
    title_slug    = track.title.replace('/', '-')
    download_name = f"{artist_slug} - {title_slug}.{ext}"

    return send_file(file_path, as_attachment=True, download_name=download_name)


#

@frontend.route('/playlist/<int:playlist_id>/export.m3u')
def export_playlist_m3u(playlist_id):
    playlist = Playlist.query.get_or_404(playlist_id)
    user     = get_current_user()

    if not playlist.is_public and (not user or playlist.user_id != user.id):
        return jsonify({'error': 'Private playlist'}), 403

    lines = ['#EXTM3U', f'#PLAYLIST:{playlist.name}']
    for pt in playlist.tracks:
        t      = pt.track
        artist = t.artist or 'Unknown'
        dur    = t.duration or -1
        lines.append(f'#EXTINF:{dur},{artist} - {t.title}')
        lines.append(url_for('static', filename=f'uploads/{t.file_key}', _external=True))

    return Response(
        '\n'.join(lines),
        mimetype='audio/x-mpegurl',
        headers={'Content-Disposition': f'attachment; filename="{playlist.name}.m3u"'}
    )


@frontend.route('/api/user/update-profile', methods=['POST'])
@jwt_required()
def update_profile():
    user = get_current_user()
    data = request.get_json() or {}

    bio          = data.get('bio', '').strip()
    display_name = data.get('display_name', '').strip()

    if hasattr(user, 'bio') and bio:
        user.bio = bio[:300]
    if hasattr(user, 'display_name') and display_name:
        user.display_name = display_name[:60]

    db.session.commit()
    return jsonify({'message': 'Profile updated'})


@frontend.route('/api/platform/stats')
def platform_stats():
    return jsonify({
        'total_tracks':   Track.query.count(),
        'total_users':    User.query.count(),
        'total_plays':    ListeningEvent.query.count(),
        'total_playlists':Playlist.query.filter_by(is_public=True).count(),
    })