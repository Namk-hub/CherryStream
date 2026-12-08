-- =====================================================
-- CherryStream (music_app) : MariaDB / MySQL 8.0 Schema
-- Run against your target database, e.g.:
--   CREATE DATABASE IF NOT EXISTS music_app CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
--   USE music_app;
--   SOURCE schema.sql;
-- =====================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP VIEW IF EXISTS `playlist_summary`;
DROP PROCEDURE IF EXISTS `add_to_playlist`;

DROP TABLE IF EXISTS `audit_log`;
DROP TABLE IF EXISTS `song_artist`;
DROP TABLE IF EXISTS `song_genre`;
DROP TABLE IF EXISTS `favourite`;
DROP TABLE IF EXISTS `playlist_song`;
DROP TABLE IF EXISTS `listening_history`;
DROP TABLE IF EXISTS `playlist`;
DROP TABLE IF EXISTS `song`;
DROP TABLE IF EXISTS `genre`;
DROP TABLE IF EXISTS `album`;
DROP TABLE IF EXISTS `artist_social_link`;
DROP TABLE IF EXISTS `artist`;
DROP TABLE IF EXISTS `users`;

SET FOREIGN_KEY_CHECKS = 1;

-- ---------- Core entities ----------

CREATE TABLE `users` (
    `user_id`        INT NOT NULL AUTO_INCREMENT,
    `name`           VARCHAR(100) NOT NULL,
    `email`          VARCHAR(150) NOT NULL,
    `password_hash`  VARCHAR(255) NOT NULL,
    `role`           ENUM('ADMIN','USER') NOT NULL DEFAULT 'USER',
    `status`         ENUM('ACTIVE','BLOCKED') NOT NULL DEFAULT 'ACTIVE',
    `created_at`     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (`user_id`),
    UNIQUE KEY `email` (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `artist` (
    `artist_id`    INT NOT NULL AUTO_INCREMENT,
    `artist_name`  VARCHAR(120) NOT NULL,
    `country`      VARCHAR(60) DEFAULT NULL,
    PRIMARY KEY (`artist_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `artist_social_link` (
    `artist_id`  INT NOT NULL,
    `link`       VARCHAR(255) NOT NULL,
    PRIMARY KEY (`artist_id`, `link`),
    FOREIGN KEY (`artist_id`) REFERENCES `artist` (`artist_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `album` (
    `album_id`      INT NOT NULL AUTO_INCREMENT,
    `album_name`    VARCHAR(150) NOT NULL,
    `release_date`  DATE DEFAULT NULL,
    `cover_path`    VARCHAR(255) DEFAULT NULL,
    PRIMARY KEY (`album_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `genre` (
    `genre_id`    INT NOT NULL AUTO_INCREMENT,
    `genre_name`  VARCHAR(60) NOT NULL,
    PRIMARY KEY (`genre_id`),
    UNIQUE KEY `genre_name` (`genre_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `song` (
    `song_id`       INT NOT NULL AUTO_INCREMENT,
    `title`         VARCHAR(150) NOT NULL,
    `duration`      INT NOT NULL,
    `release_date`  DATE DEFAULT NULL,
    `file_path`     VARCHAR(255) NOT NULL,
    `album_id`      INT DEFAULT NULL,
    `cover_path`    VARCHAR(255) DEFAULT NULL,
    PRIMARY KEY (`song_id`),
    KEY `idx_song_title` (`title`),
    KEY `idx_song_album` (`album_id`),
    CONSTRAINT `chk_song_duration` CHECK (`duration` > 0),
    FOREIGN KEY (`album_id`) REFERENCES `album` (`album_id`)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `playlist` (
    `playlist_id`    INT NOT NULL AUTO_INCREMENT,
    `playlist_name`  VARCHAR(100) NOT NULL,
    `description`    VARCHAR(255) DEFAULT NULL,
    `created_at`     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `user_id`        INT NOT NULL,
    `cover_path`     VARCHAR(255) DEFAULT NULL,
    PRIMARY KEY (`playlist_id`),
    UNIQUE KEY `user_id` (`user_id`, `playlist_name`),
    FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `listening_history` (
    `history_id`     INT NOT NULL AUTO_INCREMENT,
    `user_id`        INT NOT NULL,
    `song_id`        INT NOT NULL,
    `played_at`      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `play_duration`  INT NOT NULL DEFAULT 0,
    PRIMARY KEY (`history_id`),
    KEY `idx_history_user_time` (`user_id`, `played_at`),
    KEY `idx_history_song` (`song_id`),
    CONSTRAINT `chk_play_duration` CHECK (`play_duration` >= 0),
    FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`) ON DELETE CASCADE,
    FOREIGN KEY (`song_id`) REFERENCES `song` (`song_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------- Junction tables (M:N relationships) ----------

CREATE TABLE `playlist_song` (
    `playlist_id`  INT NOT NULL,
    `song_id`      INT NOT NULL,
    `position`     INT NOT NULL DEFAULT 0,
    `added_at`     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (`playlist_id`, `song_id`),
    UNIQUE KEY `playlist_id` (`playlist_id`, `position`),
    KEY `song_id` (`song_id`),
    FOREIGN KEY (`playlist_id`) REFERENCES `playlist` (`playlist_id`) ON DELETE CASCADE,
    FOREIGN KEY (`song_id`) REFERENCES `song` (`song_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `favourite` (
    `user_id`   INT NOT NULL,
    `song_id`   INT NOT NULL,
    `added_at`  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (`user_id`, `song_id`),
    KEY `song_id` (`song_id`),
    FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`) ON DELETE CASCADE,
    FOREIGN KEY (`song_id`) REFERENCES `song` (`song_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `song_genre` (
    `song_id`   INT NOT NULL,
    `genre_id`  INT NOT NULL,
    PRIMARY KEY (`song_id`, `genre_id`),
    KEY `genre_id` (`genre_id`),
    FOREIGN KEY (`song_id`) REFERENCES `song` (`song_id`) ON DELETE CASCADE,
    FOREIGN KEY (`genre_id`) REFERENCES `genre` (`genre_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `song_artist` (
    `song_id`    INT NOT NULL,
    `artist_id`  INT NOT NULL,
    `role`       ENUM('PRIMARY','FEATURED') NOT NULL DEFAULT 'PRIMARY',
    PRIMARY KEY (`song_id`, `artist_id`),
    KEY `artist_id` (`artist_id`),
    FOREIGN KEY (`song_id`) REFERENCES `song` (`song_id`) ON DELETE CASCADE,
    FOREIGN KEY (`artist_id`) REFERENCES `artist` (`artist_id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------- Audit log (populated by song triggers) ----------

CREATE TABLE `audit_log` (
    `log_id`      INT NOT NULL AUTO_INCREMENT,
    `action`      VARCHAR(20) NOT NULL,
    `table_name`  VARCHAR(40) NOT NULL,
    `record_id`   INT NOT NULL,
    `logged_at`   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (`log_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------- View ----------

CREATE SQL SECURITY INVOKER VIEW `playlist_summary` AS
SELECT p.playlist_id,
       p.playlist_name,
       p.user_id,
       COUNT(ps.song_id)            AS song_count,
       COALESCE(SUM(s.duration), 0) AS total_duration
FROM `playlist` p
LEFT JOIN `playlist_song` ps ON ps.playlist_id = p.playlist_id
LEFT JOIN `song` s           ON s.song_id = ps.song_id
GROUP BY p.playlist_id, p.playlist_name, p.user_id;

-- ---------- Triggers & Stored Procedure ----------

DELIMITER $$

-- Enforce single ADMIN account
CREATE TRIGGER `trg_single_admin_ins` BEFORE INSERT ON `users`
FOR EACH ROW
BEGIN
    IF NEW.role = 'ADMIN' AND (SELECT COUNT(*) FROM `users` WHERE `role` = 'ADMIN') >= 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only one admin is allowed';
    END IF;
END$$

CREATE TRIGGER `trg_single_admin_upd` BEFORE UPDATE ON `users`
FOR EACH ROW
BEGIN
    IF NEW.role = 'ADMIN' AND OLD.role <> 'ADMIN'
       AND (SELECT COUNT(*) FROM `users` WHERE `role` = 'ADMIN') >= 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only one admin is allowed';
    END IF;
END$$

-- Protect the ADMIN account from being deleted, demoted, or blocked
CREATE TRIGGER `trg_admin_no_demote` BEFORE UPDATE ON `users`
FOR EACH ROW
BEGIN
    IF OLD.role = 'ADMIN' AND (NEW.role <> 'ADMIN' OR NEW.status <> 'ACTIVE') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Admin cannot be demoted or blocked';
    END IF;
END$$

CREATE TRIGGER `trg_admin_no_delete` BEFORE DELETE ON `users`
FOR EACH ROW
BEGIN
    IF OLD.role = 'ADMIN' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Admin cannot be deleted';
    END IF;
END$$

-- Auto-assign next position when a track is inserted with position 0/NULL
CREATE TRIGGER `trg_playlist_position` BEFORE INSERT ON `playlist_song`
FOR EACH ROW
BEGIN
    IF NEW.position IS NULL OR NEW.position = 0 THEN
        SET NEW.position = (
            SELECT COALESCE(MAX(`position`), 0) + 1
            FROM `playlist_song`
            WHERE `playlist_id` = NEW.playlist_id
        );
    END IF;
END$$

-- Audit admin changes to songs
CREATE TRIGGER `trg_song_ai` AFTER INSERT ON `song`
FOR EACH ROW
    INSERT INTO `audit_log` (`action`, `table_name`, `record_id`)
    VALUES ('INSERT', 'song', NEW.song_id)$$

CREATE TRIGGER `trg_song_au` AFTER UPDATE ON `song`
FOR EACH ROW
    INSERT INTO `audit_log` (`action`, `table_name`, `record_id`)
    VALUES ('UPDATE', 'song', NEW.song_id)$$

CREATE TRIGGER `trg_song_ad` AFTER DELETE ON `song`
FOR EACH ROW
    INSERT INTO `audit_log` (`action`, `table_name`, `record_id`)
    VALUES ('DELETE', 'song', OLD.song_id)$$

-- Stored procedure: add a song to a playlist (position auto-assigned)
CREATE PROCEDURE `add_to_playlist`(IN p_playlist INT, IN p_song INT)
BEGIN
    INSERT INTO `playlist_song` (`playlist_id`, `song_id`)
    VALUES (p_playlist, p_song);
END$$

DELIMITER ;
