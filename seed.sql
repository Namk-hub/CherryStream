-- =====================================================
-- CherryStream (music_app) : Clean Sample Seed Data
-- Run ONCE after schema.sql.
-- After importing, run: python scripts/set_admin_password.py
-- =====================================================

-- 1. Seed the single ADMIN account (run scripts/set_admin_password.py to set a real hash)
INSERT INTO `users` (`name`, `email`, `password_hash`, `role`, `status`)
VALUES ('Admin', 'admin@musicapp.com', 'REPLACE_WITH_HASH', 'ADMIN', 'ACTIVE');

-- 2. Demo listener accounts (user_id 2..4)
INSERT INTO `users` (`name`, `email`, `password_hash`, `role`, `status`) VALUES
('Asha',  'asha@example.com',  'demo_hash', 'USER', 'ACTIVE'),
('Ravi',  'ravi@example.com',  'demo_hash', 'USER', 'ACTIVE'),
('Meera', 'meera@example.com', 'demo_hash', 'USER', 'BLOCKED');

-- 3. Artists & social links
INSERT INTO `artist` (`artist_name`, `country`) VALUES
('Danyvin',   'India'),
('HoggyArt',  'UK'),
('Sub_clair', 'USA');

INSERT INTO `artist_social_link` (`artist_id`, `link`) VALUES
(1, 'https://example.com/danyvin');

-- 4. Albums & Genres
INSERT INTO `album` (`album_name`, `release_date`, `cover_path`) VALUES
('First Light', '2024-01-10', NULL),
('Night Drive', '2025-03-05', NULL);

INSERT INTO `genre` (`genre_name`) VALUES
('Pop'),
('Rock'),
('Lo-fi'),
('Soft Music');

-- 5. Sample songs matching files in sample_media/ (transaction + audit_log trigger)
START TRANSACTION;
INSERT INTO `song` (`title`, `duration`, `release_date`, `file_path`, `album_id`, `cover_path`) VALUES
('Indie Pop Music',   210, '2026-01-10', 'songs/629c060da3_danyvin-indie-pop-music-631888.mp3',   NULL, 'covers/3fa5a9d410_16-21-18-862_200x200.jpg'),
('Fashion',           185, '2024-01-10', 'songs/f62e66d644_sub_clair-fashion-638457.mp3',          1,    'covers/c2285b3ecf_16-34-26-983_200x200.jpg'),
('Fairy Tale Whimsy', 240, '2025-03-05', 'songs/3291c1793a_hoggyart-fairy-tale-whimsy-534148.mp3', NULL, 'covers/5a8ce4834c_15-05-24-16_200x200.png'),
('Christmas',         160, '2025-06-01', 'songs/6214818b70_sub_clair-christmas-640379.mp3',        NULL, 'covers/56327d9e1b_17-11-52-743_200x200.jpg');

INSERT INTO `song_genre` (`song_id`, `genre_id`) VALUES
(1, 1),
(2, 1),
(3, 2),
(3, 4),
(4, 3);

INSERT INTO `song_artist` (`song_id`, `artist_id`, `role`) VALUES
(1, 1, 'PRIMARY'),
(2, 3, 'PRIMARY'),
(3, 2, 'PRIMARY'),
(3, 3, 'FEATURED'),
(4, 3, 'PRIMARY');
COMMIT;

-- 6. Sample playlists, tracks (via stored procedure), favourites, and history
INSERT INTO `playlist` (`playlist_name`, `description`, `user_id`, `cover_path`) VALUES
('Morning', 'Wake up',    2, NULL),
('Drive',   'Road songs', 3, NULL);

CALL `add_to_playlist`(1, 1);
CALL `add_to_playlist`(1, 2);
CALL `add_to_playlist`(2, 3);

INSERT INTO `favourite` (`user_id`, `song_id`) VALUES
(2, 1),
(3, 1);

INSERT INTO `listening_history` (`user_id`, `song_id`, `play_duration`) VALUES
(2, 1, 210),
(2, 1, 100),
(3, 3, 240),
(3, 1, 50);
